import os
import shutil
import subprocess
import tempfile
import json
from datetime import datetime

from flask import current_app
from app.extensions import celery, db, socketio
from app.models import Job, JobTemplate, Credential, Inventory, Project, Notification
from app.services.job_history import get_job_history_limit, prune_job_history


def _emit_line(job_id, line):
    """Emit a single output line via SocketIO."""
    socketio.emit("job_output", {"line": line}, room=f"job:{job_id}", namespace="/jobs")


def _build_ansible_cmd(tpl: JobTemplate, inv_file: str, extra_env: dict, extra_vars: dict) -> list:
    """Build the ansible-playbook command list."""
    playbook_path = os.path.join(tpl.project.local_path, tpl.playbook)
    cmd = [
        "ansible-playbook",
        playbook_path,
        "-i", inv_file,
    ]
    if tpl.become:
        cmd.append("--become")
    if tpl.verbosity and tpl.verbosity > 0:
        cmd.append(f"-{'v' * min(tpl.verbosity, 4)}")
    if extra_vars:
        cmd += ["--extra-vars", json.dumps(extra_vars)]
    if tpl.target_limit and tpl.target_limit.strip():
        cmd += ["--limit", tpl.target_limit.strip()]
    if "VAULT_PASSWORD_FILE" in extra_env:
        cmd += ["--vault-password-file", extra_env.pop("VAULT_PASSWORD_FILE")]
    return cmd


@celery.task(bind=True, name="tasks.run_job")
def run_job(self, job_id: int):
    job = Job.query.get(job_id)
    if not job:
        return

    job.status = "running"
    job.started_at = datetime.utcnow()
    db.session.commit()
    _emit_line(job_id, f"[Ansible Lighthouse] Job #{job_id} started at {job.started_at.isoformat()}Z\r\n")

    tpl = job.template
    inv_file = None
    key_file = None
    vault_file = None
    local_temp_dir = None
    extra_env = os.environ.copy()
    if not current_app.config.get("ANSIBLE_HOST_KEY_CHECKING", True):
        extra_env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
    ssh_common_args = (current_app.config.get("ANSIBLE_SSH_COMMON_ARGS") or "").strip()
    if ssh_common_args:
        extra_env["ANSIBLE_SSH_COMMON_ARGS"] = ssh_common_args

    try:
        # Set Ansible local temp directory to a safe writable path
        local_temp_dir = tempfile.mkdtemp(prefix="ansible_local_temp_", dir="/tmp")
        extra_env["ANSIBLE_LOCAL_TEMP"] = local_temp_dir
        extra_env["ANSIBLE_REMOTE_TEMP"] = "/tmp"

        # --- Write inventory to temp file ---
        inv = tpl.inventory
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".ini", delete=False, prefix="at_inv_"
        ) as f:
            f.write(inv.content)
            inv_file = f.name

        # --- Handle credential ---
        if tpl.credential_id:
            cred: Credential = tpl.credential
            try:
                data = cred.get_data()
            except RuntimeError as e:
                job.status = "failed"
                job.message = str(e)
                db.session.commit()
                _emit_line(job_id, f"[Error] Credential decryption failed: {e}\r\n")
                raise
            if cred.cred_type == "ssh_key":
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".pem", delete=False, prefix="at_key_"
                ) as f:
                    f.write(data.get("private_key", ""))
                    key_file = f.name
                os.chmod(key_file, 0o600)
                extra_env["ANSIBLE_PRIVATE_KEY_FILE"] = key_file
                if data.get("username"):
                    extra_env["ANSIBLE_REMOTE_USER"] = data["username"]
                if data.get("passphrase"):
                    extra_env["ANSIBLE_SSH_PASS"] = data["passphrase"]
            elif cred.cred_type == "username_password":
                extra_env["ANSIBLE_REMOTE_USER"] = data.get("username", "")
                extra_env["ANSIBLE_SSH_PASS"] = data.get("password", "")
            elif cred.cred_type == "vault_password":
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".vault", delete=False, prefix="at_vault_"
                ) as f:
                    f.write(data.get("vault_password", ""))
                    vault_file = f.name
                os.chmod(vault_file, 0o600)
                extra_env["VAULT_PASSWORD_FILE"] = vault_file

        try:
            effective_extra_vars = job.effective_extra_vars
        except ValueError as exc:
            job.status = "failed"
            job.output = (job.output or "") + f"\r\n[Ansible Lighthouse ERROR] {exc}"
            job.finished_at = datetime.utcnow()
            db.session.commit()
            _emit_line(job_id, f"[Ansible Lighthouse ERROR] {exc}\r\n")
            return

        cmd = _build_ansible_cmd(tpl, inv_file, extra_env, effective_extra_vars)
        command_line = f"[Ansible Lighthouse] Running: {' '.join(cmd)}\r\n"
        _emit_line(job_id, command_line)

        proc = subprocess.Popen(
            cmd,
            cwd=tpl.project.local_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=extra_env,
            text=True,
            bufsize=1,
        )

        output_lines = [command_line]
        output_buffer = []
        for i, line in enumerate(iter(proc.stdout.readline, "")):
            output_lines.append(line)
            output_buffer.append(line)
            if len(output_buffer) >= 20:
                # Persist incremental output so polling clients see progress
                # without manual page refresh.
                job.output = (job.output or "") + "".join(output_buffer)
                output_buffer = []
                db.session.commit()
            # Check for cancellation every 20 lines to avoid per-line DB round-trips
            if i % 20 == 0:
                db.session.expire(job)
                db.session.refresh(job)
                if job.status == "cancelled":
                    proc.terminate()
                    break
            _emit_line(job_id, line)

        proc.wait()
        exit_code = proc.returncode

        job = Job.query.get(job_id)  # re-fetch after possible cancel
        if output_buffer:
            job.output = (job.output or "") + "".join(output_buffer)
        if job.status != "cancelled":
            job.status = "success" if exit_code == 0 else "failed"
        job.exit_code = exit_code
        # Keep final output consistent even if incremental writes happened.
        job.output = "".join(output_lines)
        job.finished_at = datetime.utcnow()
        db.session.commit()
        prune_job_history(get_job_history_limit(current_app.config.get("JOB_HISTORY_LIMIT", 500)))

        _emit_line(
            job_id,
            f"\r\n[Ansible Lighthouse] Job finished with status: {job.status} (exit code {exit_code})\r\n",
        )
        socketio.emit("job_done", {"status": job.status, "exit_code": exit_code}, room=f"job:{job_id}", namespace="/jobs")

        # --- Send notifications ---
        if tpl.notifications_enabled:
            _dispatch_notifications(tpl, job)

    except Exception as exc:
        # Broker unreachable at startup — the task never actually ran, so
        # don't retry (a retry would just re-queue into a dead broker and
        # leave the job stuck in "pending"). Fail it immediately instead.
        self.ignore_result = True
        job = Job.query.get(job_id)
        if job:
            job.status = "failed"
            job.output = (job.output or "") + f"\r\n[Ansible Lighthouse ERROR] {exc}"
            job.finished_at = datetime.utcnow()
            db.session.commit()
            prune_job_history(get_job_history_limit(current_app.config.get("JOB_HISTORY_LIMIT", 500)))
        _emit_line(job_id, f"[Ansible Lighthouse ERROR] {exc}\r\n")
        socketio.emit("job_done", {"status": "failed", "exit_code": -1}, room=f"job:{job_id}", namespace="/jobs")
        raise

    finally:
        # Clean up temp files
        for path in [inv_file, key_file, vault_file]:
            if path and os.path.exists(path):
                os.unlink(path)
        if local_temp_dir and os.path.isdir(local_temp_dir):
            shutil.rmtree(local_temp_dir, ignore_errors=True)


def _dispatch_notifications(tpl: JobTemplate, job: Job):
    from app.extensions import mail as _mail
    from flask_mail import Message
    from flask import current_app
    import requests as _requests

    for notif in tpl.notifications.all():
        trigger = (job.status == "success" and notif.on_success) or (
            job.status == "failed" and notif.on_failure
        )
        if not trigger:
            continue
        try:
            cfg = notif.config
            if notif.notif_type == "email":
                recipients = [r.strip() for r in cfg.get("recipients", "").split(",") if r.strip()]
                if recipients:
                    subject = f"[Ansible Lighthouse] Job #{job.id} {job.status.upper()}: {tpl.name}"
                    body = (
                        f"Job #{job.id} for template '{tpl.name}' finished with status: {job.status}\n"
                        f"Duration: {job.duration}\n"
                        f"Exit code: {job.exit_code}\n"
                    )
                    msg = Message(subject=subject, recipients=recipients, body=body)
                    _mail.send(msg)
            elif notif.notif_type == "webhook":
                url = cfg.get("url", "")
                if url:
                    _requests.post(
                        url,
                        json={
                            "job_id": job.id,
                            "template": tpl.name,
                            "status": job.status,
                            "exit_code": job.exit_code,
                            "duration": job.duration,
                        },
                        timeout=10,
                    )
        except Exception as exc:
            # Don't fail the job because of notification errors
            pass
