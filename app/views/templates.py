import json

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from app.extensions import db
from app.models import JobTemplate, Project, Inventory, Credential, Job
from app.decorators import operator_required

templates_bp = Blueprint("templates", __name__, url_prefix="/templates")


@templates_bp.route("/")
@login_required
def index():
    templates = JobTemplate.query.order_by(JobTemplate.name).all()
    return render_template("templates/index.html", templates=templates)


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
    # Redirect immediately so operators see the live job page without waiting
    # on broker connectivity from this request. The detail page enqueues
    # asynchronously and shows clear errors if the pipeline is down.
    flash(f"Job #{job.id} launched.", "success")
    return redirect(url_for("jobs.detail", job_id=job.id, autostart=1))
