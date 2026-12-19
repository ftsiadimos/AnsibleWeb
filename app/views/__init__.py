from app.views.auth import auth_bp
from app.views.dashboard import dashboard_bp
from app.views.projects import projects_bp
from app.views.inventories import inventories_bp
from app.views.credentials import credentials_bp
from app.views.templates import templates_bp
from app.views.jobs import jobs_bp
from app.views.schedules import schedules_bp
from app.views.notifications import notifications_bp
from app.views.users import users_bp
from app.views.satellite_sync import satellite_sync_bp
from app.views.about import about_bp
from app.views.workflows import workflows_bp

__all__ = [
    "auth_bp",
    "dashboard_bp",
    "projects_bp",
    "inventories_bp",
    "credentials_bp",
    "templates_bp",
    "jobs_bp",
    "schedules_bp",
    "notifications_bp",
    "users_bp",
    "satellite_sync_bp",
    "about_bp",
    "workflows_bp",
]
