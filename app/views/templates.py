import json

from flask import Blueprint, current_app, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from sqlalchemy import or_
from app.extensions import db
from app.models import JobTemplate, Project, Inventory, Credential, Job
from app.decorators import operator_required
from app.services.job_history import get_job_history_limit, prune_job_history

templates_bp = Blueprint("templates", __name__, url_prefix="/templates")


@templates_bp.route("/")
@login_required
def index():
    search_query = request.args.get("q", "").strip()
    per_page_raw = (request.args.get("per_page", "10") or "10").strip().lower()
    if per_page_raw not in {"10", "15", "20", "all"}:
        per_page_raw = "10"
    selected_per_page = per_page_raw
    page = 1 if selected_per_page == "all" else request.args.get("page", 1, type=int)

    query = JobTemplate.query.join(Project).join(Inventory)
    if search_query:
        like = f"%{search_query}%"
        query = query.filter(
            or_(
                JobTemplate.name.ilike(like),
                JobTemplate.description.ilike(like),
                JobTemplate.playbook.ilike(like),
                Project.name.ilike(like),
                Inventory.name.ilike(like),
            )
        )
    ordered_query = query.order_by(JobTemplate.name)
    if selected_per_page == "all":
        total_rows = ordered_query.count()
        pagination = ordered_query.paginate(
            page=1, per_page=max(total_rows, 1), error_out=False
        )
    else:
        pagination = ordered_query.paginate(
            page=page, per_page=int(selected_per_page), error_out=False
        )

    return render_template(
        "templates/index.html",
        templates=pagination.items,
        pagination=pagination,
        search_query=search_query,
        selected_per_page=selected_per_page,
    )


@templates_bp.route("/new", methods=["GET", "POST"])
@login_required
@operator_required
def create():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        project_id = request.form.get("project_id", type=int)
        playbook = request.form.get("playbook", "").strip()
        inventory_id = request.form.get("inventory_id", type=int)
        credential_id = request.form.get("credential_id", type=int) or None
        target_limit = request.form.get("target_limit", "").strip()
        extra_vars_raw = request.form.get("extra_vars", "{}").strip()
        verbosity = request.form.get("verbosity", 0, type=int)
        become = bool(request.form.get("become"))
        notifications_enabled = bool(request.form.get("notifications_enabled"))
        description = request.form.get("description", "").strip()

        try:
            extra_vars_raw = json.dumps(
                JobTemplate.parse_extra_vars(extra_vars_raw), indent=2
            )
        except ValueError as exc:
            flash(str(exc), "danger")
        else:
            if not name or not project_id or not playbook or not inventory_id:
                flash("Name, project, playbook, and inventory are required.", "danger")
            else:
                tpl = JobTemplate(
                    name=name,
                    project_id=project_id,
                    playbook=playbook,
                    inventory_id=inventory_id,
                    credential_id=credential_id,
                    target_limit=target_limit,
                    extra_vars_raw=extra_vars_raw,
                    verbosity=verbosity,
                    become=become,
                    notifications_enabled=notifications_enabled,
                    description=description,
                )
                db.session.add(tpl)
                db.session.commit()
                flash(f"Job template '{name}' created.", "success")
                return redirect(url_for("templates.detail", tpl_id=tpl.id))

    projects = Project.query.filter_by(status="ok").order_by(Project.name).all()
    inventories = Inventory.query.order_by(Inventory.name).all()
    credentials = Credential.query.order_by(Credential.name).all()
    return render_template(
        "templates/form.html",
        template=None,
        projects=projects,
        inventories=inventories,
        credentials=credentials,
    )


@templates_bp.route("/<int:tpl_id>")
@login_required
def detail(tpl_id):
    tpl = JobTemplate.query.get_or_404(tpl_id)
    recent_jobs = tpl.jobs.order_by(Job.created_at.desc()).limit(10).all()
    return render_template("templates/detail.html", template=tpl, recent_jobs=recent_jobs)


@templates_bp.route("/<int:tpl_id>/edit", methods=["GET", "POST"])
@login_required
@operator_required
def edit(tpl_id):
    tpl = JobTemplate.query.get_or_404(tpl_id)
    if request.method == "POST":
        name = request.form.get("name", tpl.name).strip()
        project_id = request.form.get("project_id", tpl.project_id, type=int)
        playbook = request.form.get("playbook", tpl.playbook).strip()
        inventory_id = request.form.get("inventory_id", tpl.inventory_id, type=int)
        credential_id = request.form.get("credential_id", type=int) or None
        target_limit = request.form.get("target_limit", "").strip()
        extra_vars_raw = request.form.get("extra_vars", "{}").strip()
        verbosity = request.form.get("verbosity", 0, type=int)
        become = bool(request.form.get("become"))
        notifications_enabled = bool(request.form.get("notifications_enabled"))
        description = request.form.get("description", "").strip()

        if not name or not project_id or not playbook or not inventory_id:
            flash("Name, project, playbook, and inventory are required.", "danger")
        else:
            try:
                extra_vars_raw = json.dumps(
                    JobTemplate.parse_extra_vars(extra_vars_raw), indent=2
                )
            except ValueError as exc:
                flash(str(exc), "danger")
            else:
                tpl.name = name
                tpl.project_id = project_id
                tpl.playbook = playbook
                tpl.inventory_id = inventory_id
                tpl.credential_id = credential_id
                tpl.target_limit = target_limit
                tpl.extra_vars_raw = extra_vars_raw
                tpl.verbosity = verbosity
                tpl.become = become
                tpl.notifications_enabled = notifications_enabled
                tpl.description = description
                db.session.commit()
                flash("Job template updated.", "success")
                return redirect(url_for("templates.detail", tpl_id=tpl.id))

    projects = Project.query.filter_by(status="ok").order_by(Project.name).all()
    inventories = Inventory.query.order_by(Inventory.name).all()
    credentials = Credential.query.order_by(Credential.name).all()
    return render_template(
        "templates/form.html",
        template=tpl,
        projects=projects,
        inventories=inventories,
        credentials=credentials,
    )


@templates_bp.route("/<int:tpl_id>/delete", methods=["POST"])
@login_required
@operator_required
def delete(tpl_id):
    tpl = JobTemplate.query.get_or_404(tpl_id)
    db.session.delete(tpl)
    db.session.commit()
    flash(f"Job template '{tpl.name}' deleted.", "success")
    return redirect(url_for("templates.index"))


@templates_bp.route("/<int:tpl_id>/launch", methods=["POST"])
@login_required
@operator_required
def launch(tpl_id):
    tpl = JobTemplate.query.get_or_404(tpl_id)
    try:
        tpl.extra_vars
    except ValueError as exc:
        flash(f"Cannot launch job template: {exc}", "danger")
        return redirect(url_for("templates.edit", tpl_id=tpl.id))
    job = Job(
        template_id=tpl.id,
        status="pending",
        launched_by_id=current_user.id,
    )
    db.session.add(job)
    db.session.commit()
    prune_job_history(get_job_history_limit(current_app.config.get("JOB_HISTORY_LIMIT", 500)))
    # Redirect immediately so operators see the live job page without waiting
    # on broker connectivity from this request. The detail page enqueues
    # asynchronously and shows clear errors if the pipeline is down.
    flash(f"Job #{job.id} launched.", "success")
    return redirect(url_for("jobs.detail", job_id=job.id, autostart=1))
