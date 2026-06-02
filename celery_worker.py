"""
Celery worker entry point.

Start worker:   celery -A celery_worker.celery worker --loglevel=info
Start beat:     celery -A celery_worker.celery beat --loglevel=info
"""
import eventlet
eventlet.monkey_patch()

from app import create_app
from app.extensions import celery

app = create_app()
app.app_context().push()
