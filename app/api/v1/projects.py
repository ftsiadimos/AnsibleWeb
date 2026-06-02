from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity
from app.models import Project, User
from app.extensions import db
from app.tasks.project_tasks import sync_project

api_projects_bp = Blueprint("api_projects", __name__, url_prefix="/api/v1/projects")


def _project_dict(p):
    return {
        "id": p.id,
        "name": p.name,
        "git_url": p.git_url,
        "branch": p.branch,
        "status": p.status,
        "last_synced_at": p.last_synced_at.isoformat() if p.last_synced_at else None,
    }


@api_projects_bp.route("/", methods=["GET"])
@jwt_required()
def list_projects():
    return jsonify([_project_dict(p) for p in Project.query.all()])


@api_projects_bp.route("/<int:project_id>/sync", methods=["POST"])
@jwt_required()
def api_sync(project_id):
    project = Project.query.get_or_404(project_id)
    project.status = "syncing"
    db.session.commit()
    task = sync_project.delay(project_id)
    return jsonify({"task_id": task.id, "status": "syncing"}), 202
