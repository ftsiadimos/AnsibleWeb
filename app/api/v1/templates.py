from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity
from app.models import JobTemplate
from app.extensions import db

api_templates_bp = Blueprint("api_templates", __name__, url_prefix="/api/v1/templates")


def _tpl_dict(t):
    return {
        "id": t.id,
        "name": t.name,
        "project_id": t.project_id,
        "playbook": t.playbook,
        "inventory_id": t.inventory_id,
        "credential_id": t.credential_id,
        "target_limit": t.target_limit,
        "verbosity": t.verbosity,
        "become": t.become,
    }


@api_templates_bp.route("/", methods=["GET"])
@jwt_required()
def list_templates():
    return jsonify([_tpl_dict(t) for t in JobTemplate.query.all()])


@api_templates_bp.route("/<int:tpl_id>", methods=["GET"])
@jwt_required()
def get_template(tpl_id):
    t = JobTemplate.query.get_or_404(tpl_id)
    return jsonify(_tpl_dict(t))
