from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity
from app.models import Job, JobTemplate, User
from app.extensions import db
from app.tasks.job_tasks import run_job
from app.services.job_history import get_job_history_limit, prune_job_history

api_jobs_bp = Blueprint("api_jobs", __name__, url_prefix="/api/v1/jobs")


def _job_dict(j):
    return {
        "id": j.id,
        "template_id": j.template_id,
        "status": j.status,
        "started_at": j.started_at.isoformat() if j.started_at else None,
        "finished_at": j.finished_at.isoformat() if j.finished_at else None,
        "exit_code": j.exit_code,
        "duration": j.duration,
    }


@api_jobs_bp.route("/", methods=["GET"])
@jwt_required()
def list_jobs():
    page = request.args.get("page", 1, type=int)
    pagination = Job.query.order_by(Job.created_at.desc()).paginate(
        page=page, per_page=20, error_out=False
    )
    return jsonify(
        {
            "items": [_job_dict(j) for j in pagination.items],
            "total": pagination.total,
            "page": pagination.page,
            "pages": pagination.pages,
        }
    )


@api_jobs_bp.route("/<int:job_id>", methods=["GET"])
@jwt_required()
def get_job(job_id):
    j = Job.query.get_or_404(job_id)
    d = _job_dict(j)
    d["output"] = j.output
    return jsonify(d)


@api_jobs_bp.route("/", methods=["POST"])
@jwt_required()
def launch_job():
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True) or {}
    tpl_id = data.get("template_id")
    if not tpl_id:
        return jsonify({"error": "template_id is required"}), 400
    tpl = JobTemplate.query.get(tpl_id)
    if not tpl:
        return jsonify({"error": "Template not found"}), 404

    job = Job(template_id=tpl.id, status="pending", launched_by_id=user_id)
    db.session.add(job)
    db.session.commit()
    prune_job_history(get_job_history_limit(current_app.config.get("JOB_HISTORY_LIMIT", 500)))

    # Fast broker check: return quickly instead of hanging request when Redis
    # is unreachable or broker host is misconfigured.
    from app.extensions import celery
    try:
        conn = celery.connection()
        conn.ensure_connection(max_retries=0, timeout=2)
        conn.release()
    except Exception as exc:
        current_app.logger.exception("Task pipeline unavailable before enqueue for job #%s", job.id)
        job.status = "failed"
        job.output = (job.output or "") + (
            f"\r\n[Ansible Lighthouse ERROR] Could not queue the job — task broker unavailable: {exc}"
        )
        db.session.commit()
        return jsonify({"error": f"task broker unavailable: {exc}"}), 503

    # If the broker (Redis) is unreachable, fail the job immediately instead of
    # leaving it stuck in "pending" forever.
    try:
        task = run_job.delay(job.id)
    except Exception as exc:
        current_app.logger.exception("Failed to enqueue job #%s", job.id)
        job.status = "failed"
        job.output = (job.output or "") + (
            f"\r\n[Ansible Lighthouse ERROR] Could not queue the job — task broker unavailable: {exc}"
        )
        db.session.commit()
        return jsonify({"error": f"task broker unavailable: {exc}"}), 503

    job.celery_task_id = task.id
    db.session.commit()
    return jsonify(_job_dict(job)), 202
