from flask import Blueprint
from app.api.v1.auth import api_auth_bp
from app.api.v1.jobs import api_jobs_bp
from app.api.v1.projects import api_projects_bp
from app.api.v1.templates import api_templates_bp

__all__ = ["api_auth_bp", "api_jobs_bp", "api_projects_bp", "api_templates_bp"]
