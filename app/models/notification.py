import json
from datetime import datetime
from app.extensions import db


NOTIFICATION_TYPES = {
    "email": "Email",
    "webhook": "Webhook (HTTP POST)",
}


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    job_template_id = db.Column(db.Integer, db.ForeignKey("job_templates.id"), nullable=False)
    notif_type = db.Column(db.String(20), nullable=False)  # email / webhook
    config_raw = db.Column(db.Text, default="{}")
    on_success = db.Column(db.Boolean, default=True)
    on_failure = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def config(self):
        try:
            return json.loads(self.config_raw or "{}")
        except (json.JSONDecodeError, TypeError):
            return {}

    @config.setter
    def config(self, value):
        self.config_raw = json.dumps(value if isinstance(value, dict) else {})

    @property
    def type_label(self):
        return NOTIFICATION_TYPES.get(self.notif_type, self.notif_type)

    def __repr__(self):
        return f"<Notification {self.name} ({self.notif_type})>"
