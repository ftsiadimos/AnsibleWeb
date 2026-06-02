from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required
from app.extensions import db
from app.models import Schedule, JobTemplate
from app.decorators import operator_required

schedules_bp = Blueprint("schedules", __name__, url_prefix="/schedules")


@schedules_bp.route("/")
@login_required
def index():
    schedules = Schedule.query.order_by(Schedule.name).all()
    return render_template("schedules/index.html", schedules=schedules)


@schedules_bp.route("/new", methods=["GET", "POST"])
@login_required
@operator_required
def create():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        job_template_id = request.form.get("job_template_id", type=int)
        cron_expression = request.form.get("cron_expression", "").strip()
        enabled = bool(request.form.get("enabled"))

        if not name or not job_template_id or not cron_expression:
            flash("Name, job template, and cron expression are required.", "danger")
        else:
            sched = Schedule(
                name=name,
                job_template_id=job_template_id,
                cron_expression=cron_expression,
                enabled=enabled,
            )
            db.session.add(sched)
            db.session.commit()
            flash(f"Schedule '{name}' created.", "success")
            return redirect(url_for("schedules.index"))

    templates = JobTemplate.query.order_by(JobTemplate.name).all()
    return render_template("schedules/form.html", schedule=None, templates=templates)


@schedules_bp.route("/<int:sched_id>/edit", methods=["GET", "POST"])
@login_required
@operator_required
def edit(sched_id):
    sched = Schedule.query.get_or_404(sched_id)
    if request.method == "POST":
        sched.name = request.form.get("name", sched.name).strip()
        sched.job_template_id = request.form.get("job_template_id", sched.job_template_id, type=int)
        sched.cron_expression = request.form.get("cron_expression", sched.cron_expression).strip()
        sched.enabled = bool(request.form.get("enabled"))
        db.session.commit()
        flash("Schedule updated.", "success")
        return redirect(url_for("schedules.index"))
    templates = JobTemplate.query.order_by(JobTemplate.name).all()
    return render_template("schedules/form.html", schedule=sched, templates=templates)


@schedules_bp.route("/<int:sched_id>/toggle", methods=["POST"])
@login_required
@operator_required
def toggle(sched_id):
    sched = Schedule.query.get_or_404(sched_id)
    sched.enabled = not sched.enabled
    db.session.commit()
    state = "enabled" if sched.enabled else "disabled"
    flash(f"Schedule '{sched.name}' {state}.", "info")
    return redirect(url_for("schedules.index"))


@schedules_bp.route("/<int:sched_id>/delete", methods=["POST"])
@login_required
@operator_required
def delete(sched_id):
    sched = Schedule.query.get_or_404(sched_id)
    db.session.delete(sched)
    db.session.commit()
    flash(f"Schedule '{sched.name}' deleted.", "success")
    return redirect(url_for("schedules.index"))
