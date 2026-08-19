import os

# Only patch eventlet when running the Flask app directly (not when imported
# by the Celery worker — eventlet.monkey_patch() breaks Celery's prefork pool).
if os.environ.get("CELERY_WORKER") != "1":
    import eventlet
    eventlet.monkey_patch()

from flask import Flask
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
        notifications_bp, users_bp,
    )
    from app.api.v1 import api_auth_bp, api_jobs_bp, api_projects_bp, api_templates_bp

    for bp in [
        auth_bp, dashboard_bp, projects_bp, inventories_bp,
        credentials_bp, templates_bp, jobs_bp, schedules_bp,
        notifications_bp, users_bp,
        api_auth_bp, api_jobs_bp, api_projects_bp, api_templates_bp,
    ]:
        app.register_blueprint(bp)

    # Register SocketIO event handlers
    from . import sockets  # noqa: F401

    # Bootstrap admin user on first run
    with app.app_context():
        db.create_all()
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
            f"[AnsibleTower] Created admin user: {app.config['ADMIN_USERNAME']} "
            f"(password: {app.config['ADMIN_PASSWORD']})"
        )
