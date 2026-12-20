import os

from flask import Flask
from sqlalchemy import inspect, text
from app.config import config_map
from app.extensions import db, login_manager, socketio, mail, jwt, celery, init_celery


def create_app(config_name=None):
    if config_name is None:
        config_name = os.environ.get("FLASK_ENV", "default")

    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_map.get(config_name, config_map["default"]))

    # Ensure projects root exists
    os.makedirs(app.config["PROJECTS_ROOT"], exist_ok=True)

    # Extensions
    db.init_app(app)
    login_manager.init_app(app)
    mail.init_app(app)
    jwt.init_app(app)
    socketio.init_app(
        app,
        async_mode="eventlet",
        cors_allowed_origins="*",
        message_queue=app.config["CELERY_BROKER_URL"],
    )
    init_celery(app, celery)

    # Configure Celery Beat schedule
    from celery.schedules import crontab
    celery.conf.beat_schedule = {
        "tick-schedules-every-minute": {
            "task": "tasks.tick_schedules",
            "schedule": crontab(minute="*"),
        },
    }

    # Login manager
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        from app.models.user import User
        return User.query.get(int(user_id))

    # Register blueprints
    from app.views import (
        auth_bp, dashboard_bp, projects_bp, inventories_bp,
        credentials_bp, templates_bp, jobs_bp, schedules_bp,
        notifications_bp, users_bp, satellite_sync_bp, about_bp, workflows_bp,
    )
    from app.api.v1 import api_auth_bp, api_jobs_bp, api_projects_bp, api_templates_bp

    for bp in [
        auth_bp, dashboard_bp, projects_bp, inventories_bp,
        credentials_bp, templates_bp, jobs_bp, schedules_bp,
        notifications_bp, users_bp, satellite_sync_bp, about_bp, workflows_bp,
        api_auth_bp, api_jobs_bp, api_projects_bp, api_templates_bp,
    ]:
        app.register_blueprint(bp)

    # Register SocketIO event handlers
    from . import sockets  # noqa: F401

    # Bootstrap admin user on first run
    with app.app_context():
        db.create_all()
        _ensure_schema_updates()
        _bootstrap_admin(app)

    return app


def _bootstrap_admin(app):
    from app.models.user import User
    if User.query.count() == 0:
        admin = User(
            username=app.config["ADMIN_USERNAME"],
            email=app.config["ADMIN_EMAIL"],
            role="admin",
        )
        admin.set_password(app.config["ADMIN_PASSWORD"])
        db.session.add(admin)
        db.session.commit()
        print(
            f"[Ansible Lighthouse] Created admin user: {app.config['ADMIN_USERNAME']} "
            f"(password: {app.config['ADMIN_PASSWORD']})"
        )


def _ensure_schema_updates():
    """Apply lightweight schema updates for existing databases without migrations."""
    with db.engine.begin() as conn:
        inspector = inspect(conn)
        table_names = set(inspector.get_table_names())

        if "job_templates" in table_names:
            columns = {col["name"] for col in inspector.get_columns("job_templates")}
            if "target_limit" not in columns:
                conn.execute(
                    text("ALTER TABLE job_templates ADD COLUMN target_limit VARCHAR(255) DEFAULT ''")
                )

        if "satellite_sync_settings" in table_names:
            columns = {col["name"] for col in inspector.get_columns("satellite_sync_settings")}
            if "include_host_ip" not in columns:
                conn.execute(
                    text("ALTER TABLE satellite_sync_settings ADD COLUMN include_host_ip BOOLEAN DEFAULT 0")
                )
            if "sync_host_facts" not in columns:
                conn.execute(
                    text("ALTER TABLE satellite_sync_settings ADD COLUMN sync_host_facts BOOLEAN DEFAULT 0")
                )

        if "jobs" in table_names:
            columns = {col["name"] for col in inspector.get_columns("jobs")}
            if "workflow_run_id" not in columns:
                conn.execute(text("ALTER TABLE jobs ADD COLUMN workflow_run_id INTEGER"))
            if "workflow_step_id" not in columns:
                conn.execute(text("ALTER TABLE jobs ADD COLUMN workflow_step_id INTEGER"))
            if "extra_vars_override_raw" not in columns:
                conn.execute(text("ALTER TABLE jobs ADD COLUMN extra_vars_override_raw TEXT"))

        if "users" in table_names:
            columns = {col["name"] for col in inspector.get_columns("users")}
            if "theme_preference" not in columns:
                conn.execute(
                    text("ALTER TABLE users ADD COLUMN theme_preference VARCHAR(10) DEFAULT 'dark'")
                )
                conn.execute(
                    text("UPDATE users SET theme_preference = 'dark' WHERE theme_preference IS NULL")
                )

        if "workflow_runs" in table_names:
            columns = {col["name"] for col in inspector.get_columns("workflow_runs")}
            if "context_vars_raw" not in columns:
                conn.execute(text("ALTER TABLE workflow_runs ADD COLUMN context_vars_raw TEXT DEFAULT '{}'"))
