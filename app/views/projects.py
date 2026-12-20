import os
from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app
from flask_login import login_required
from sqlalchemy.exc import IntegrityError
from app.extensions import db
from app.models import Project
from app.decorators import operator_required
from app.tasks.project_tasks import sync_project

projects_bp = Blueprint("projects", __name__, url_prefix="/projects")


@projects_bp.route("/")
@login_required
def index():
    projects = Project.query.order_by(Project.name).all()
    return render_template("projects/index.html", projects=projects)


@projects_bp.route("/new", methods=["GET", "POST"])
@login_required
@operator_required
def create():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        git_url = request.form.get("git_url", "").strip()
        branch = request.form.get("branch", "main").strip() or "main"
        description = request.form.get("description", "").strip()

        if not name or not git_url:
            flash("Name and Git URL are required.", "danger")
            return render_template("projects/form.html", project=None)

        project = Project(
            name=name,
            git_url=git_url,
            branch=branch,
            description=description,
            local_path=os.path.join(
                current_app.config["PROJECTS_ROOT"],
                f"project_{name.replace(' ', '_').lower()}",
            ),
        )
        db.session.add(project)
        db.session.commit()
        flash(f"Project '{name}' created. Trigger a sync to clone the repo.", "success")
        return redirect(url_for("projects.detail", project_id=project.id))

    return render_template("projects/form.html", project=None)


@projects_bp.route("/<int:project_id>")
@login_required
def detail(project_id):
    project = Project.query.get_or_404(project_id)
    return render_template("projects/detail.html", project=project)


@projects_bp.route("/<int:project_id>/edit", methods=["GET", "POST"])
@login_required
@operator_required
def edit(project_id):
    project = Project.query.get_or_404(project_id)
    if request.method == "POST":
        project.name = request.form.get("name", project.name).strip()
        project.git_url = request.form.get("git_url", project.git_url).strip()
        project.branch = request.form.get("branch", project.branch).strip() or "main"
        project.description = request.form.get("description", "").strip()
        db.session.commit()
        flash("Project updated.", "success")
        return redirect(url_for("projects.detail", project_id=project.id))
    return render_template("projects/form.html", project=project)


@projects_bp.route("/<int:project_id>/delete", methods=["POST"])
@login_required
@operator_required
def delete(project_id):
    project = Project.query.get_or_404(project_id)
    if project.job_templates.count() > 0:
        flash(
            "Cannot delete this project because it is used in one or more job templates.",
            "danger",
        )
        return redirect(url_for("projects.detail", project_id=project.id))

    db.session.delete(project)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(
            "Cannot delete this project because it is used in one or more job templates.",
            "danger",
        )
        return redirect(url_for("projects.detail", project_id=project.id))
    flash(f"Project '{project.name}' deleted.", "success")
    return redirect(url_for("projects.index"))


@projects_bp.route("/<int:project_id>/playbooks")
@login_required
def playbooks(project_id):
    from flask import jsonify
    project = Project.query.get_or_404(project_id)
    return jsonify(project.playbook_files())


@projects_bp.route("/<int:project_id>/sync", methods=["POST"])
@login_required
@operator_required
def sync(project_id):
    project = Project.query.get_or_404(project_id)
    project.status = "syncing"
    db.session.commit()
    task = sync_project.delay(project_id)
    flash("Sync started. Refresh the page to see the status.", "info")
    return redirect(url_for("projects.detail", project_id=project.id))
