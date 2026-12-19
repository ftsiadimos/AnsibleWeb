from datetime import datetime
import json

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from app.decorators import operator_required
from app.extensions import db
from app.models import Job, JobTemplate, WorkflowRun, WorkflowStep, WorkflowTemplate

workflows_bp = Blueprint("workflows", __name__, url_prefix="/workflows")


def _read_steps_from_form():
    template_ids = request.form.getlist("job_template_id")
    stage_orders = request.form.getlist("stage_order")
    on_failures = request.form.getlist("on_failure")
    steps = []
    for idx, raw_tpl_id in enumerate(template_ids):
        tpl_id = (raw_tpl_id or "").strip()
        if not tpl_id:
            continue
        try:
            tpl_id_int = int(tpl_id)
        except ValueError:
            continue
        raw_stage = stage_orders[idx].strip() if idx < len(stage_orders) and stage_orders[idx] else ""
        try:
            stage_order = int(raw_stage) if raw_stage else (len(steps) + 1)
        except ValueError:
            stage_order = len(steps) + 1
        if stage_order < 1:
            stage_order = 1
        on_failure = (
            on_failures[idx].strip() if idx < len(on_failures) and on_failures[idx] else "stop"
        )
        if on_failure not in ("stop", "continue"):
            on_failure = "stop"
        steps.append(
            {
                "job_template_id": tpl_id_int,
                "step_order": stage_order,
                "on_failure": on_failure,
            }
        )
    steps.sort(key=lambda item: item["step_order"])
    return steps


def _step_templates_exist(steps_payload):
    template_ids = {step["job_template_id"] for step in steps_payload}
    if not template_ids:
        return False
    existing = (
        db.session.query(JobTemplate.id)
        .filter(JobTemplate.id.in_(template_ids))
        .count()
    )
    return existing == len(template_ids)


@workflows_bp.route("/")
@login_required
def index():
    search_query = request.args.get("q", "").strip()
    per_page_raw = (request.args.get("per_page", "10") or "10").strip().lower()
    if per_page_raw not in {"10", "15", "20", "all"}:
        per_page_raw = "10"
    selected_per_page = per_page_raw
    page = 1 if selected_per_page == "all" else request.args.get("page", 1, type=int)

    query = WorkflowTemplate.query
    if search_query:
        like = f"%{search_query}%"
        query = query.filter(
            or_(
                WorkflowTemplate.name.ilike(like),
                WorkflowTemplate.description.ilike(like),
            )
        )
    ordered_query = query.order_by(WorkflowTemplate.name)
    if selected_per_page == "all":
        total_rows = ordered_query.count()
        pagination = ordered_query.paginate(
            page=1, per_page=max(total_rows, 1), error_out=False
        )
    else:
        pagination = ordered_query.paginate(
            page=page, per_page=int(selected_per_page), error_out=False
        )

    recent_runs = WorkflowRun.query.order_by(WorkflowRun.created_at.desc()).limit(20).all()
    return render_template(
        "workflows/index.html",
        workflows=pagination.items,
        recent_runs=recent_runs,
        pagination=pagination,
        search_query=search_query,
        selected_per_page=selected_per_page,
    )


@workflows_bp.route("/new", methods=["GET", "POST"])
@login_required
@operator_required
def create():
    templates = JobTemplate.query.order_by(JobTemplate.name).all()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        stop_on_failure = bool(request.form.get("stop_on_failure"))
        steps_payload = _read_steps_from_form()

        if not name:
            flash("Workflow name is required.", "danger")
        elif not steps_payload:
            flash("Workflow must include at least one job template step.", "danger")
        elif not _step_templates_exist(steps_payload):
            flash("Workflow contains one or more invalid job templates.", "danger")
        else:
            workflow = WorkflowTemplate(
                name=name,
                description=description,
                stop_on_failure=stop_on_failure,
            )
            db.session.add(workflow)
            db.session.flush()
            for step in steps_payload:
                db.session.add(
                    WorkflowStep(
                        workflow_template_id=workflow.id,
                        job_template_id=step["job_template_id"],
                        step_order=step["step_order"],
                        on_failure=step["on_failure"],
                    )
                )
            db.session.commit()
            flash(f"Workflow template '{workflow.name}' created.", "success")
            return redirect(url_for("workflows.detail", workflow_id=workflow.id))

    return render_template("workflows/form.html", workflow=None, templates=templates)


@workflows_bp.route("/<int:workflow_id>")
@login_required
def detail(workflow_id):
    workflow = WorkflowTemplate.query.get_or_404(workflow_id)
    steps = workflow.steps.order_by(WorkflowStep.step_order, WorkflowStep.id).all()
    recent_runs = workflow.runs.order_by(WorkflowRun.created_at.desc()).limit(20).all()
    return render_template(
        "workflows/detail.html",
        workflow=workflow,
        steps=steps,
        recent_runs=recent_runs,
    )


@workflows_bp.route("/<int:workflow_id>/edit", methods=["GET", "POST"])
@login_required
@operator_required
def edit(workflow_id):
    workflow = WorkflowTemplate.query.get_or_404(workflow_id)
    templates = JobTemplate.query.order_by(JobTemplate.name).all()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        stop_on_failure = bool(request.form.get("stop_on_failure"))
        steps_payload = _read_steps_from_form()

        if not name:
            flash("Workflow name is required.", "danger")
        elif not steps_payload:
            flash("Workflow must include at least one job template step.", "danger")
        elif not _step_templates_exist(steps_payload):
            flash("Workflow contains one or more invalid job templates.", "danger")
        else:
            workflow.name = name
            workflow.description = description
            workflow.stop_on_failure = stop_on_failure
            WorkflowStep.query.filter_by(workflow_template_id=workflow.id).delete()
            for step in steps_payload:
                db.session.add(
                    WorkflowStep(
                        workflow_template_id=workflow.id,
                        job_template_id=step["job_template_id"],
                        step_order=step["step_order"],
                        on_failure=step["on_failure"],
                    )
                )
            db.session.commit()
            flash("Workflow template updated.", "success")
            return redirect(url_for("workflows.detail", workflow_id=workflow.id))

    steps = workflow.steps.order_by(WorkflowStep.step_order, WorkflowStep.id).all()
    return render_template(
        "workflows/form.html",
        workflow=workflow,
        steps=steps,
        templates=templates,
    )


@workflows_bp.route("/<int:workflow_id>/delete", methods=["POST"])
@login_required
@operator_required
def delete(workflow_id):
    workflow = WorkflowTemplate.query.get_or_404(workflow_id)
    db.session.delete(workflow)
    db.session.commit()
    flash(f"Workflow template '{workflow.name}' deleted.", "success")
    return redirect(url_for("workflows.index"))


@workflows_bp.route("/<int:workflow_id>/launch", methods=["POST"])
@login_required
@operator_required
def launch(workflow_id):
    from app.tasks.workflow_tasks import run_workflow

    workflow = WorkflowTemplate.query.get_or_404(workflow_id)
    if workflow.steps.count() == 0:
        flash("Cannot launch workflow without steps.", "danger")
        return redirect(url_for("workflows.edit", workflow_id=workflow.id))

    launch_context_raw = request.form.get("launch_context", "{}").strip() or "{}"
    try:
        launch_context = json.loads(launch_context_raw)
    except json.JSONDecodeError as exc:
        flash(f"Launch context JSON is invalid: {exc.msg}", "danger")
        return redirect(url_for("workflows.detail", workflow_id=workflow.id))
    if not isinstance(launch_context, dict):
        flash("Launch context must be a JSON object.", "danger")
        return redirect(url_for("workflows.detail", workflow_id=workflow.id))

    run = WorkflowRun(
        workflow_template_id=workflow.id,
        status="pending",
        launched_by_id=current_user.id,
        output="",
        context_vars_raw=json.dumps(launch_context, indent=2, sort_keys=True),
    )
    db.session.add(run)
    db.session.commit()

    try:
        task = run_workflow.apply_async(args=[run.id], retry=False)
    except Exception as exc:
        current_app.logger.exception("Failed to enqueue workflow run #%s", run.id)
        run.status = "failed"
        run.finished_at = datetime.utcnow()
        run.output = (
            f"[Workflow ERROR] Could not queue the workflow run — task broker unavailable: {exc}\r\n"
        )
        db.session.commit()
        flash(f"Could not launch workflow: {exc}", "danger")
    else:
        run.celery_task_id = task.id
        db.session.commit()
        flash(f"Workflow run #{run.id} launched.", "success")

    return redirect(url_for("workflows.run_detail", run_id=run.id))


@workflows_bp.route("/runs/<int:run_id>")
@login_required
def run_detail(run_id):
    run = WorkflowRun.query.get_or_404(run_id)
    jobs = Job.query.filter_by(workflow_run_id=run.id).order_by(Job.created_at.asc()).all()
    return render_template("workflows/run_detail.html", run=run, jobs=jobs)


@workflows_bp.route("/runs/<int:run_id>/cancel", methods=["POST"])
@login_required
@operator_required
def cancel_run(run_id):
    from app.extensions import celery

    run = WorkflowRun.query.get_or_404(run_id)
    if run.status not in ("pending", "running"):
        flash("Workflow run is not active.", "info")
        return redirect(url_for("workflows.run_detail", run_id=run.id))

    if run.celery_task_id:
        celery.control.revoke(run.celery_task_id, terminate=True)

    active_jobs = Job.query.filter(
        Job.workflow_run_id == run.id,
        Job.status.in_(("pending", "running")),
    ).all()
    for job in active_jobs:
        if job.celery_task_id:
            celery.control.revoke(job.celery_task_id, terminate=True)
        job.status = "cancelled"
        job.finished_at = datetime.utcnow()

    run.status = "cancelled"
    run.finished_at = datetime.utcnow()
    run.output = (run.output or "") + (
        f"[Workflow] Run cancelled at {run.finished_at.isoformat()}Z.\r\n"
    )
    db.session.commit()
    flash(f"Workflow run #{run.id} cancelled.", "warning")
    return redirect(url_for("workflows.run_detail", run_id=run.id))
