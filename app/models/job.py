from datetime import datetime
import json

from app.extensions import db


class Job(db.Model):
    __tablename__ = "jobs"

    id = db.Column(db.Integer, primary_key=True)
    template_id = db.Column(db.Integer, db.ForeignKey("job_templates.id"), nullable=False)
    status = db.Column(db.String(20), default="pending")  # pending/running/success/failed/cancelled
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    launched_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    output = db.Column(db.Text, default="")
    exit_code = db.Column(db.Integer, nullable=True)
    celery_task_id = db.Column(db.String(64), nullable=True, index=True)
    workflow_run_id = db.Column(db.Integer, nullable=True, index=True)
    workflow_step_id = db.Column(db.Integer, nullable=True)
    extra_vars_override_raw = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    workflow_step = db.relationship(
        "WorkflowStep",
        primaryjoin="foreign(Job.workflow_step_id) == WorkflowStep.id",
        viewonly=True,
        lazy="joined",
    )

    @property
    def effective_extra_vars(self):
        if self.extra_vars_override_raw:
            try:
                data = json.loads(self.extra_vars_override_raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid workflow extra vars override JSON: {exc.msg}") from exc
            if not isinstance(data, dict):
                raise ValueError("Workflow extra vars override must be a JSON object.")
            return data
        return self.template.extra_vars

    @property
    def duration(self):
        if self.started_at and self.finished_at:
            delta = self.finished_at - self.started_at
            return str(delta).split(".")[0]
        return None

    @property
    def is_stale_pending(self) -> bool:
        """True when a pending job was never picked up by the worker.

        A healthy worker flips jobs to "running" within seconds, so a pending
        job older than 2 minutes means the broker/worker pipeline is broken
        (e.g. Redis down or Celery worker not running).
        """
        if self.status != "pending":
            return False
        created = self.created_at
        if created is None:
            return True
        age = datetime.utcnow() - created
        return age.total_seconds() > 120

    @property
    def effective_status(self) -> str:
        """Status shown in the UI, accounting for stale pending jobs."""
        return "failed" if self.is_stale_pending else self.status

    @property
    def status_badge_class(self):
        return {
            "pending": "secondary",
            "running": "primary",
            "success": "success",
            "failed": "danger",
            "cancelled": "warning",
        }.get(self.status, "secondary")

    def __repr__(self):
        return f"<Job #{self.id} {self.status}>"
