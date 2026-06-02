from flask import Blueprint, render_template
from flask_login import login_required
from app.models import Job, Project, JobTemplate, Inventory

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
@login_required
def index():
    recent_jobs = (
        Job.query.order_by(Job.created_at.desc()).limit(10).all()
    )
    stats = {
        "projects": Project.query.count(),
        "templates": JobTemplate.query.count(),
        "inventories": Inventory.query.count(),
        "jobs_total": Job.query.count(),
        "jobs_running": Job.query.filter_by(status="running").count(),
        "jobs_success": Job.query.filter_by(status="success").count(),
        "jobs_failed": Job.query.filter_by(status="failed").count(),
    }
    return render_template("dashboard/index.html", recent_jobs=recent_jobs, stats=stats)
