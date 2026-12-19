from app.extensions import db
from app.models import AppSetting, Job


SETTING_KEY = "job_history_limit"
TERMINAL_STATUSES = ("success", "failed", "cancelled")


def _coerce_limit(value, default):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def get_job_history_limit(default_limit: int) -> int:
    setting = AppSetting.query.filter_by(key=SETTING_KEY).first()
    if setting is None:
        return default_limit
    return _coerce_limit(setting.value, default_limit)


def set_job_history_limit(limit: int, default_limit: int) -> int:
    normalized = _coerce_limit(limit, default_limit)
    setting = AppSetting.query.filter_by(key=SETTING_KEY).first()
    if setting is None:
        setting = AppSetting(key=SETTING_KEY, value=str(normalized))
        db.session.add(setting)
    else:
        setting.value = str(normalized)
    db.session.commit()
    return normalized


def prune_job_history(limit: int) -> int:
    normalized = _coerce_limit(limit, 500)
    ordered_terminal_jobs = Job.query.filter(
        Job.status.in_(TERMINAL_STATUSES)
    ).order_by(Job.created_at.desc(), Job.id.desc())
    to_delete = ordered_terminal_jobs.offset(normalized).all()
    if not to_delete:
        return 0
    for job in to_delete:
        db.session.delete(job)
    db.session.commit()
    return len(to_delete)
