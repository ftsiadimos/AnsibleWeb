import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-insecure-key"
    ENCRYPTION_KEY = (os.environ.get("ENCRYPTION_KEY") or "").encode()

    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or \
        f"sqlite:///{os.path.join(BASE_DIR, '..', 'ansibletower.db')}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,   # test connection before use; discard stale ones
        "pool_recycle": 300,     # recycle connections every 5 minutes
    }

    # Celery
    CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/0")
    CELERY_RESULT_BACKEND = os.environ.get(
        "CELERY_RESULT_BACKEND", "redis://localhost:6379/1"
    )
    CELERY_BEAT_SCHEDULE_FILENAME = "/tmp/celerybeat-schedule"

    # Broker (Redis) connectivity — fail fast instead of hanging when Redis is down
    CELERY_BROKER_TIMEOUT = int(os.environ.get("CELERY_BROKER_TIMEOUT", "5"))
    CELERY_BROKER_MAX_RETRIES = int(os.environ.get("CELERY_BROKER_MAX_RETRIES", "3"))

    # Flask-Mail
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "localhost")
    MAIL_PORT = int(os.environ.get("MAIL_PORT") or 587)
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "true").lower() == "true"
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER", "noreply@ansibletower")

    # Ansible SSH host key checking
    ANSIBLE_HOST_KEY_CHECKING = os.environ.get("ANSIBLE_HOST_KEY_CHECKING", "true").lower() == "true"
    # Accept new host keys automatically and store them in a writable location
    # inside the container. Changed/forged keys are still rejected.
    ANSIBLE_SSH_COMMON_ARGS = os.environ.get(
        "ANSIBLE_SSH_COMMON_ARGS",
        "-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/tmp/ansible_known_hosts",
    )

    # JWT
    JWT_SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-insecure-key"
    JWT_ACCESS_TOKEN_EXPIRES = 3600  # 1 hour

    # Projects storage
    PROJECTS_ROOT = os.environ.get(
        "PROJECTS_ROOT", os.path.join(BASE_DIR, "..", "projects")
    )

    # Socket.IO async mode
    SOCKETIO_ASYNC_MODE = "eventlet"

    # Admin bootstrap
    ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME") or "admin"
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "admin"
    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL") or "admin@example.com"

    # Job history retention
    JOB_HISTORY_LIMIT = int(os.environ.get("JOB_HISTORY_LIMIT") or 500)


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False


config_map = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
