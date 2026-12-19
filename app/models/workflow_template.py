from datetime import datetime

from app.extensions import db


class WorkflowTemplate(db.Model):
    __tablename__ = "workflow_templates"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, default="")
    stop_on_failure = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    steps = db.relationship(
        "WorkflowStep",
        backref="workflow_template",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="WorkflowStep.step_order, WorkflowStep.id",
    )
    runs = db.relationship(
        "WorkflowRun",
        backref="workflow_template",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<WorkflowTemplate {self.name}>"


class WorkflowStep(db.Model):
    __tablename__ = "workflow_steps"

    id = db.Column(db.Integer, primary_key=True)
    workflow_template_id = db.Column(
        db.Integer, db.ForeignKey("workflow_templates.id"), nullable=False, index=True
    )
    job_template_id = db.Column(
        db.Integer, db.ForeignKey("job_templates.id"), nullable=False
    )
    step_order = db.Column(db.Integer, nullable=False)
    on_failure = db.Column(db.String(16), default="stop", nullable=False)

    job_template = db.relationship("JobTemplate", lazy="joined")

    def __repr__(self):
        return (
            f"<WorkflowStep workflow_template_id={self.workflow_template_id} "
            f"step_order={self.step_order} job_template_id={self.job_template_id}>"
        )


class WorkflowRun(db.Model):
    __tablename__ = "workflow_runs"

    id = db.Column(db.Integer, primary_key=True)
    workflow_template_id = db.Column(
        db.Integer, db.ForeignKey("workflow_templates.id"), nullable=False
    )
    status = db.Column(
        db.String(20), default="pending", nullable=False
    )  # pending/running/success/failed/cancelled
    launched_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    celery_task_id = db.Column(db.String(64), nullable=True, index=True)
    output = db.Column(db.Text, default="")
    context_vars_raw = db.Column(db.Text, default="{}")
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    launched_by_user = db.relationship("User", lazy="joined")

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
        return f"<WorkflowRun #{self.id} {self.status}>"
