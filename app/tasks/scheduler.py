"""
Celery Beat scheduler that polls the Schedule table and enqueues run_job
for any enabled schedules whose next_run_at is due.
"""
from datetime import datetime, timedelta

from croniter import croniter
from flask import current_app

from app.extensions import celery, db
from app.models import Schedule, Job
from app.services.job_history import get_job_history_limit, prune_job_history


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
                prune_job_history(
                    get_job_history_limit(
                        current_app.config.get("JOB_HISTORY_LIMIT", 500)
                    )
                )
                try:
                    task = run_job.delay(job.id)
                except Exception as exc:
                    # Broker unreachable — don't leave the job stuck in "pending"
                    current_app.logger.exception(
                        "Failed to enqueue scheduled job #%s", job.id
                    )
                    job.status = "failed"
                    job.output = (job.output or "") + (
                        f"\r\n[Ansible Lighthouse ERROR] Could not queue the job — task broker unavailable: {exc}"
                    )
                else:
                    job.celery_task_id = task.id
                sched.last_run_at = now
                db.session.commit()
        except Exception:
            db.session.rollback()
