from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify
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


@jobs_bp.route("/<int:job_id>/output")
@login_required
def output(job_id):
    """Return current job output as JSON (used for polling fallback)."""
    job = Job.query.get_or_404(job_id)
    return jsonify({"status": job.status, "output": job.output or ""})
