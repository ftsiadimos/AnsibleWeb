from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_socketio import SocketIO
from flask_mail import Mail
from flask_jwt_extended import JWTManager
from celery import Celery

db = SQLAlchemy()
login_manager = LoginManager()
socketio = SocketIO()
mail = Mail()
jwt = JWTManager()

# Celery instance — configured later in create_app via init_celery()
celery = Celery(__name__)


def init_celery(app, celery_instance):
    """Configure Celery using Flask app config and push an app context for tasks."""
    celery_instance.conf.update(
        broker_url=app.config["CELERY_BROKER_URL"],
        result_backend=app.config["CELERY_RESULT_BACKEND"],
        beat_schedule_filename=app.config.get("CELERY_BEAT_SCHEDULE_FILENAME"),
        # Fail fast on publish from web/API requests; do not block retries
        # while users wait on the "Launch" request.
        task_publish_retry=False,
        task_publish_retry_policy={"max_retries": 0},
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        # Fail fast when the broker (Redis) is unreachable instead of hanging
        # forever — otherwise jobs stay "pending" with no error.
        broker_transport_options={
            "max_retries": app.config.get("CELERY_BROKER_MAX_RETRIES", 3),
            "interval_start": 0,
            "interval_step": 1,
            "interval_max": 2,
        },
        result_backend_transport_options={
            "retry_policy": {
                "timeout": app.config.get("CELERY_BROKER_TIMEOUT", 5)
            }
        },
        broker_connection_timeout=app.config.get("CELERY_BROKER_TIMEOUT", 5),
        broker_connection_retry_on_startup=True,
    )

    class ContextTask(celery_instance.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery_instance.Task = ContextTask
    return celery_instance
