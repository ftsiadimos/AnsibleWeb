import json
from datetime import datetime
from app.extensions import db


class JobTemplate(db.Model):
    __tablename__ = "job_templates"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, default="")
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    playbook = db.Column(db.String(256), nullable=False)
    inventory_id = db.Column(db.Integer, db.ForeignKey("inventories.id"), nullable=False)
    credential_id = db.Column(db.Integer, db.ForeignKey("credentials.id"), nullable=True)
    extra_vars_raw = db.Column(db.Text, default="{}")  # stored as JSON string
    verbosity = db.Column(db.Integer, default=0)  # 0-4
    become = db.Column(db.Boolean, default=False)
    notifications_enabled = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    jobs = db.relationship("Job", backref="template", lazy="dynamic", cascade="all, delete-orphan")
    schedules = db.relationship("Schedule", backref="job_template", lazy="dynamic", cascade="all, delete-orphan")
    notifications = db.relationship("Notification", backref="job_template", lazy="dynamic", cascade="all, delete-orphan")

    @property
    def extra_vars(self):
        try:
            return json.loads(self.extra_vars_raw or "{}")
        except (json.JSONDecodeError, TypeError):
            return {}

    @extra_vars.setter
    def extra_vars(self, value):
        if isinstance(value, dict):
            self.extra_vars_raw = json.dumps(value)
        else:
            self.extra_vars_raw = value or "{}"

    def __repr__(self):
        return f"<JobTemplate {self.name}>"
