from datetime import datetime
from app.extensions import db


class Inventory(db.Model):
    __tablename__ = "inventories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, default="")
    # Inline content — INI or YAML text
    content = db.Column(db.Text, default="[all]\n# add hosts here\n")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    job_templates = db.relationship("JobTemplate", backref="inventory", lazy="dynamic")

    def __repr__(self):
        return f"<Inventory {self.name}>"
