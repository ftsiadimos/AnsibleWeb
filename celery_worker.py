"""
Celery worker entry point.

Start worker:   celery -A celery_worker.celery worker --loglevel=info
Start beat:     celery -A celery_worker.celery beat --loglevel=info
"""
import eventlet
eventlet.monkey_patch()

from app import create_app
from app.extensions import celery

# Import all task modules so Celery discovers and registers them.
# Without these imports the worker will not recognize task names like
# "tasks.run_job" or "tasks.tick_schedules" and messages will sit
# in the Redis queue forever (jobs stuck in "pending").
import app.tasks.job_tasks   # noqa: F401
import app.tasks.project_tasks  # noqa: F401
import app.tasks.scheduler   # noqa: F401

app = create_app()
app.app_context().push()
