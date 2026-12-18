from datetime import datetime

from flask import Blueprint, current_app, render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from app.extensions import db
from app.models import Job
from app.decorators import operator_required

jobs_bp = Blueprint("jobs", __name__, url_prefix="/jobs")


@jobs_bp.route("/")
@login_required
def index():
    page = request.args.get("page", 1, type=int)
    status_filter = request.args.get("status", "")
    query = Job.query.order_by(Job.created_at.desc())
    if status_filter:
        query = query.filter_by(status=status_filter)
    pagination = query.paginate(page=page, per_page=20, error_out=False)
    return render_template(
        "jobs/index.html",
        jobs=pagination.items,
        pagination=pagination,
        status_filter=status_filter,
    )


@jobs_bp.route("/<int:job_id>")
@login_required
def detail(job_id):
    job = Job.query.get_or_404(job_id)
    return render_template("jobs/detail.html", job=job)


@jobs_bp.route("/<int:job_id>/cancel", methods=["POST"])
@login_required
@operator_required
def cancel(job_id):
    from app.extensions import celery
    job = Job.query.get_or_404(job_id)
    if job.status in ("pending", "running"):
        if job.celery_task_id:
            celery.control.revoke(job.celery_task_id, terminate=True)
        job.status = "cancelled"
        db.session.commit()
        flash(f"Job #{job_id} cancelled.", "warning")
    else:
        flash("Job is not running.", "info")
    return redirect(url_for("jobs.detail", job_id=job_id))


@jobs_bp.route("/<int:job_id>/enqueue", methods=["POST"])
@login_required
@operator_required
def enqueue(job_id):
    """Queue a pending job for execution (used by live-view autostart)."""
    from app.tasks.job_tasks import run_job

    job = Job.query.get_or_404(job_id)
    if job.status != "pending":
        return jsonify({"ok": False, "error": f"job is {job.status}, not pending"}), 409

    if job.celery_task_id:
        return jsonify({"ok": True, "task_id": job.celery_task_id, "already_queued": True})

    try:
        task = run_job.apply_async(args=[job.id], retry=False)
    except Exception as exc:
        current_app.logger.exception("Failed to enqueue job #%s", job.id)
        job.status = "failed"
        job.output = (job.output or "") + (
            f"\r\n[Ansible Lighthouse ERROR] Could not queue the job — task broker unavailable: {exc}"
        )
        job.finished_at = datetime.utcnow()
        db.session.commit()
        return jsonify({"ok": False, "error": f"task broker unavailable: {exc}"}), 503

    job.celery_task_id = task.id
    db.session.commit()
    return jsonify({"ok": True, "task_id": task.id})


@jobs_bp.route("/<int:job_id>/output")
@login_required
def output(job_id):
    """Return current job output as JSON (used for polling fallback)."""
    job = Job.query.get_or_404(job_id)
    return jsonify({"status": job.effective_status, "output": job.output or ""})


@jobs_bp.route("/worker-status")
@login_required
def worker_status():
    """Report whether the Celery pipeline (broker + worker) is reachable.

    Used by the UI to warn operators that pending jobs cannot be processed
    while Redis and/or the Celery worker is down.
    """
    from app.extensions import celery

    broker_error = None
    try:
        conn = celery.connection()
        conn.ensure_connection(max_retries=0, timeout=2)
        conn.release()
        broker_ok = True
    except Exception as exc:
        broker_ok = False
        broker_error = str(exc)

    worker_error = None
    worker_ok = False
    if broker_ok:
        try:
            inspect = celery.control.inspect(timeout=1)
            # ping() returns dict(worker_name -> {'ok': 'pong'}) when workers
            # are alive, or None/{} when no workers are connected.
            ping_result = inspect.ping() if inspect else None
            worker_ok = bool(ping_result)
            if not worker_ok:
                worker_error = "no running celery workers responded to ping"
        except Exception as exc:
            worker_error = str(exc)

    return jsonify(
        {
            "broker_ok": broker_ok,
            "worker_ok": worker_ok,
            "pipeline_ok": broker_ok and worker_ok,
            "error": broker_error or worker_error,
        }
    )
