import time
import json
from datetime import datetime
from collections import defaultdict

from flask import current_app
from jinja2 import Template

from app.extensions import celery, db
from app.models import Job, WorkflowRun, WorkflowStep
from app.services.job_history import get_job_history_limit, prune_job_history


TERMINAL_JOB_STATUSES = {"success", "failed", "cancelled"}
WORKFLOW_EXPORT_PREFIX = "WORKFLOW_EXPORT_JSON:"


def _append_run_output(run: WorkflowRun, line: str) -> None:
    run.output = (run.output or "") + line
    db.session.commit()


def _read_context(run: WorkflowRun) -> dict:
    try:
        value = json.loads(run.context_vars_raw or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(value, dict):
        return {}
    return value


def _write_context(run: WorkflowRun, context_vars: dict) -> None:
    run.context_vars_raw = json.dumps(context_vars, indent=2, sort_keys=True)
    db.session.commit()


def _render_workflow_vars(value, context_vars):
    if isinstance(value, str):
        return Template(value).render(workflow=context_vars)
    if isinstance(value, list):
        return [_render_workflow_vars(item, context_vars) for item in value]
    if isinstance(value, dict):
        return {
            key: _render_workflow_vars(item, context_vars)
            for key, item in value.items()
        }
    return value


def _extract_exported_vars(job: Job) -> dict:
    output = job.output or ""
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if not stripped.startswith(WORKFLOW_EXPORT_PREFIX):
            continue
        payload = stripped[len(WORKFLOW_EXPORT_PREFIX):].strip()
        if not payload:
            continue
        try:
            value = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return {}


@celery.task(bind=True, name="tasks.run_workflow")
def run_workflow(self, workflow_run_id: int):
    from app.tasks.job_tasks import run_job

    run = WorkflowRun.query.get(workflow_run_id)
    if run is None:
        return

    workflow = run.workflow_template
    steps = workflow.steps.order_by(WorkflowStep.step_order, WorkflowStep.id).all()
    if not steps:
        run.status = "failed"
        run.started_at = datetime.utcnow()
        run.finished_at = datetime.utcnow()
        run.output = (run.output or "") + "[Workflow] No steps are configured.\r\n"
        db.session.commit()
        return

    run.status = "running"
    run.started_at = datetime.utcnow()
    db.session.commit()
    _append_run_output(
        run,
        f"[Workflow] Run #{run.id} started for template '{workflow.name}' at "
        f"{run.started_at.isoformat()}Z\r\n",
    )
    context_vars = _read_context(run)
    if context_vars:
        _append_run_output(
            run,
            f"[Workflow] Initial context: {json.dumps(context_vars, sort_keys=True)}\r\n",
        )

    try:
        steps_by_stage = defaultdict(list)
        for step in steps:
            steps_by_stage[step.step_order].append(step)

        for stage in sorted(steps_by_stage.keys()):
            stage_steps = steps_by_stage[stage]
            stage_jobs = []
            _append_run_output(
                run,
                f"[Workflow] Stage {stage}: launching {len(stage_steps)} job template(s).\r\n",
            )
            for step in stage_steps:
                rendered_extra_vars = _render_workflow_vars(step.job_template.extra_vars, context_vars)
                job = Job(
                    template_id=step.job_template_id,
                    status="pending",
                    launched_by_id=run.launched_by_id,
                    workflow_run_id=run.id,
                    workflow_step_id=step.id,
                    extra_vars_override_raw=json.dumps(rendered_extra_vars),
                )
                db.session.add(job)
                db.session.commit()
                prune_job_history(get_job_history_limit(current_app.config.get("JOB_HISTORY_LIMIT", 500)))

                _append_run_output(
                    run,
                    f"[Workflow] Stage {stage}: launched job #{job.id} "
                    f"for template '{step.job_template.name}'.\r\n",
                )

                try:
                    task = run_job.apply_async(args=[job.id], retry=False)
                except Exception as exc:
                    current_app.logger.exception(
                        "Failed to enqueue workflow job #%s for workflow run #%s", job.id, run.id
                    )
                    job.status = "failed"
                    job.output = (job.output or "") + (
                        f"\r\n[Ansible Lighthouse ERROR] Could not queue the job — task broker unavailable: {exc}"
                    )
                    job.finished_at = datetime.utcnow()
                    run.status = "failed"
                    run.finished_at = datetime.utcnow()
                    _append_run_output(
                        run,
                        f"[Workflow] Stage {stage} failed to queue job #{job.id}: {exc}\r\n",
                    )
                    db.session.commit()
                    return

                job.celery_task_id = task.id
                db.session.commit()
                stage_jobs.append((step, job))

            pending_jobs = {job.id: (step, job) for step, job in stage_jobs}
            while pending_jobs:
                completed = []
                for job_id, (step, job) in pending_jobs.items():
                    db.session.expire(job)
                    db.session.refresh(job)
                    if job.status in TERMINAL_JOB_STATUSES:
                        completed.append(job_id)
                        _append_run_output(
                            run,
                            f"[Workflow] Stage {stage}: job #{job.id} "
                            f"('{step.job_template.name}') finished with status {job.status}.\r\n",
                        )
                for job_id in completed:
                    pending_jobs.pop(job_id, None)
                if pending_jobs:
                    time.sleep(2)

            stage_failed = False
            can_continue = True
            for step, job in stage_jobs:
                db.session.expire(job)
                db.session.refresh(job)
                if job.status == "success":
                    exported = _extract_exported_vars(job)
                    if exported:
                        context_vars.update(exported)
                        _write_context(run, context_vars)
                        _append_run_output(
                            run,
                            f"[Workflow] Stage {stage}: imported variables from job #{job.id}: "
                            f"{json.dumps(exported, sort_keys=True)}\r\n",
                        )
                    continue
                stage_failed = True
                if workflow.stop_on_failure or step.on_failure != "continue":
                    can_continue = False

            if stage_failed and not can_continue:
                run.status = "failed"
                run.finished_at = datetime.utcnow()
                _append_run_output(
                    run,
                    f"[Workflow] Run finished as failed after stage {stage} at "
                    f"{run.finished_at.isoformat()}Z.\r\n",
                )
                db.session.commit()
                return
            if stage_failed:
                _append_run_output(
                    run,
                    f"[Workflow] Stage {stage} had failures but workflow continues.\r\n",
                )

        run.status = "success"
        run.finished_at = datetime.utcnow()
        _append_run_output(
            run,
            f"[Workflow] Run finished successfully at {run.finished_at.isoformat()}Z.\r\n",
        )
        db.session.commit()
    except Exception as exc:
        current_app.logger.exception("Workflow run #%s crashed", run.id)
        run.status = "failed"
        run.finished_at = datetime.utcnow()
        _append_run_output(run, f"[Workflow ERROR] {exc}\r\n")
        db.session.commit()
        raise
