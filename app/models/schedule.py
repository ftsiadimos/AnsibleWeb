from datetime import datetime
from app.extensions import db


class Schedule(db.Model):
    __tablename__ = "schedules"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    job_template_id = db.Column(db.Integer, db.ForeignKey("job_templates.id"), nullable=False)
    cron_expression = db.Column(db.String(64), nullable=False)  # e.g. "0 2 * * *"
    enabled = db.Column(db.Boolean, default=True)
    last_run_at = db.Column(db.DateTime, nullable=True)
    next_run_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def cron_parts(self):
        """Return dict of cron parts for display."""
        parts = self.cron_expression.split()
        keys = ["minute", "hour", "day", "month", "weekday"]
        if len(parts) == 5:
            return dict(zip(keys, parts))
        return {}

    def __repr__(self):
        return f"<Schedule {self.name} ({self.cron_expression})>"
