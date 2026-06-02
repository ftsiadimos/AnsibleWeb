from datetime import datetime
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
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def duration(self):
        if self.started_at and self.finished_at:
            delta = self.finished_at - self.started_at
            return str(delta).split(".")[0]
        return None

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
