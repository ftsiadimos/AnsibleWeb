"""
Celery Beat scheduler that polls the Schedule table and enqueues run_job
for any enabled schedules whose next_run_at is due.
"""
from datetime import datetime, timedelta

from croniter import croniter

from app.extensions import celery, db
from app.models import Schedule, Job


@celery.task(name="tasks.tick_schedules")
def tick_schedules():
    """Called every minute by Celery Beat. Checks all enabled schedules."""
    now = datetime.utcnow()
    schedules = Schedule.query.filter_by(enabled=True).all()
    for sched in schedules:
        try:
            cron = croniter(sched.cron_expression, sched.last_run_at or (now - timedelta(minutes=1)))
            next_run = cron.get_next(datetime)
            sched.next_run_at = cron.get_next(datetime)

            if next_run <= now:
                from app.tasks.job_tasks import run_job
                job = Job(
                    template_id=sched.job_template_id,
                    status="pending",
                    launched_by_id=None,
                )
                db.session.add(job)
                db.session.flush()
                task = run_job.delay(job.id)
                job.celery_task_id = task.id
                sched.last_run_at = now
                db.session.commit()
        except Exception:
            db.session.rollback()
