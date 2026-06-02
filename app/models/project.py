from datetime import datetime
from app.extensions import db


class Project(db.Model):
    __tablename__ = "projects"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, default="")
    git_url = db.Column(db.String(512), nullable=False)
    branch = db.Column(db.String(128), default="main")
    local_path = db.Column(db.String(512), nullable=True)
    status = db.Column(db.String(20), default="never_synced")  # never_synced/syncing/ok/failed
    last_synced_at = db.Column(db.DateTime, nullable=True)
    sync_error = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    job_templates = db.relationship("JobTemplate", backref="project", lazy="dynamic")

    def playbook_files(self):
        """Return list of .yml/.yaml files in the project's local_path."""
        import os
        if not self.local_path or not os.path.isdir(self.local_path):
            return []
        playbooks = []
        for root, _, files in os.walk(self.local_path):
            for f in sorted(files):
                if f.endswith((".yml", ".yaml")):
                    rel = os.path.relpath(os.path.join(root, f), self.local_path)
                    playbooks.append(rel)
        return playbooks

    def __repr__(self):
        return f"<Project {self.name}>"
