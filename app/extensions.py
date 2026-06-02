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
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
    )

    class ContextTask(celery_instance.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery_instance.Task = ContextTask
    return celery_instance
