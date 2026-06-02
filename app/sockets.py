from flask_socketio import join_room, leave_room
from flask_login import current_user
from app.extensions import socketio


@socketio.on("join_job", namespace="/jobs")
def on_join_job(data):
    job_id = data.get("job_id")
    if job_id:
        join_room(f"job:{job_id}")


@socketio.on("leave_job", namespace="/jobs")
def on_leave_job(data):
    job_id = data.get("job_id")
    if job_id:
        leave_room(f"job:{job_id}")
