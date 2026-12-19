from datetime import datetime, timedelta

from flask import Blueprint, render_template, request
from flask_login import login_required
from app.models import Job, Project, Inventory

dashboard_bp = Blueprint("dashboard", __name__)

PERIOD_OPTIONS = {
    "past_week": 7,
    "past_month": 30,
    "past_quarter": 90,
}

JOB_TYPE_OPTIONS = {"all", "manual", "scheduled", "workflow"}
VIEW_OPTIONS = {"all", "pending", "running", "success", "failed", "cancelled"}


@dashboard_bp.route("/")
@login_required
def index():
    period = request.args.get("period", "past_month")
    if period not in PERIOD_OPTIONS:
        period = "past_month"

    job_type = request.args.get("job_type", "all")
    if job_type not in JOB_TYPE_OPTIONS:
        job_type = "all"

    view = request.args.get("view", "all")
    if view not in VIEW_OPTIONS:
        view = "all"

    days = PERIOD_OPTIONS[period]
    start_day = datetime.utcnow().date() - timedelta(days=days - 1)
    start_dt = datetime.combine(start_day, datetime.min.time())
    labels = []
    counts_by_day = {}
    for offset in range(days):
        day = start_day + timedelta(days=offset)
        labels.append(day.strftime("%b %d"))
        counts_by_day[day] = 0

    base_query = Job.query.filter(Job.created_at >= start_dt)
    if job_type == "manual":
        base_query = base_query.filter(
            Job.launched_by_id.isnot(None),
            Job.workflow_run_id.is_(None),
        )
    elif job_type == "scheduled":
        base_query = base_query.filter(
            Job.launched_by_id.is_(None),
            Job.workflow_run_id.is_(None),
        )
    elif job_type == "workflow":
        base_query = base_query.filter(Job.workflow_run_id.isnot(None))

    filtered_query = base_query
    if view != "all":
        filtered_query = filtered_query.filter(Job.status == view)

    base_jobs = base_query.all()
    filtered_jobs = filtered_query.all()
    for job in filtered_jobs:
        day = job.created_at.date() if job.created_at else None
        if day in counts_by_day:
            counts_by_day[day] += 1

    recent_jobs = filtered_query.order_by(Job.created_at.desc()).limit(10).all()
    status_counts = {
        "pending": 0,
        "running": 0,
        "success": 0,
        "failed": 0,
        "cancelled": 0,
    }
    for job in base_jobs:
        if job.status in status_counts:
            status_counts[job.status] += 1
    total_window_jobs = len(base_jobs)
    success_rate = (
        round((status_counts["success"] / total_window_jobs) * 100, 1)
        if total_window_jobs > 0
        else 0
    )

    stats = {
        "window_jobs_total": total_window_jobs,
        "window_jobs_success": status_counts["success"],
        "window_jobs_failed": status_counts["failed"],
        "window_jobs_running": status_counts["running"],
        "window_jobs_pending": status_counts["pending"],
        "window_success_rate": success_rate,
        "projects_total": Project.query.count(),
        "inventories_total": Inventory.query.count(),
        "jobs_total": Job.query.count(),
    }
    chart_data = [counts_by_day[start_day + timedelta(days=offset)] for offset in range(days)]
    return render_template(
        "dashboard/index.html",
        recent_jobs=recent_jobs,
        stats=stats,
        chart_labels=labels,
        chart_data=chart_data,
        selected_period=period,
        selected_job_type=job_type,
        selected_view=view,
    )
