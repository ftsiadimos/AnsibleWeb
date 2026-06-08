# Detailed Code Walkthrough — AnsibleTower Python Application

This document provides an in-depth explanation of every Python layer in the application, with special focus on how **Redis** and **Celery** interact with the rest of the code. It is intended for developers who want to understand, extend, or debug the system.

---

## Table of Contents

1. [Process Architecture Overview](#1-process-architecture-overview)
2. [Redis — What It Is and What It Does Here](#2-redis--what-it-is-and-what-it-does-here)
3. [Startup: `run.py` and `celery_worker.py`](#3-startup-runpy-and-celery_workerpy)
4. [Application Factory: `app/__init__.py`](#4-application-factory-appinitpy)
5. [Configuration: `app/config.py`](#5-configuration-appconfigpy)
6. [Extensions: `app/extensions.py`](#6-extensions-appextensionspy)
7. [Celery Internals — How Tasks Are Sent and Received](#7-celery-internals--how-tasks-are-sent-and-received)
8. [Background Tasks](#8-background-tasks)
   - 8a. [run_job — Full Execution Flow](#8a-run_job--full-execution-flow)
   - 8b. [sync_project — Git Sync](#8b-sync_project--git-sync)
   - 8c. [tick_schedules — Cron Scheduler](#8c-tick_schedules--cron-scheduler)
9. [WebSockets and Real-Time Output](#9-websockets-and-real-time-output)
   - 9a. [How Flask-SocketIO Uses Redis as a Message Bus](#9a-how-flask-socketio-uses-redis-as-a-message-bus)
   - 9b. [SocketIO Rooms](#9b-socketio-rooms)
10. [Database Models](#10-database-models)
11. [Views / HTTP Request Handlers](#11-views--http-request-handlers)
12. [Decorators and RBAC](#12-decorators-and-rbac)
13. [REST API (JWT)](#13-rest-api-jwt)
14. [Job Cancellation](#14-job-cancellation)
15. [Notification Dispatch](#15-notification-dispatch)
16. [Data Flow Diagrams](#16-data-flow-diagrams)

---

## 1. Process Architecture Overview

The application runs as **four separate OS processes** that communicate exclusively through Redis:

```
┌────────────────────────┐      HTTP / WebSocket      ┌─────────────┐
│  Flask + SocketIO      │◄──────────────────────────►│   Browser   │
│  (run.py)              │                             └─────────────┘
│  port 5000             │
└──────────┬─────────────┘
           │ push task message          pull task result
           │ subscribe to pubsub        publish pubsub events
           ▼
┌────────────────────────┐
│         REDIS          │
│  DB 0 → task queue     │  (broker)
│  DB 1 → task results   │  (result backend)
│  pubsub → WS events    │  (message queue for SocketIO)
└──────────┬─────────────┘
           │ consume task messages
           ▼
┌───────────────────────┐     ┌───────────────────────┐
│  Celery Worker        │     │  Celery Beat           │
│  (celery_worker.py)   │     │  (celery_worker.py)    │
│  runs run_job,        │     │  fires tick_schedules  │
│  sync_project, etc.   │     │  every minute          │
└───────────────────────┘     └───────────────────────┘
```

All four processes import the same `create_app()` factory so they share identical configuration, models, and extension instances — but each runs independently.

---

## 2. Redis — What It Is and What It Does Here

Redis is a fast in-memory data store. This application uses it in **three distinct roles**:

### Role 1: Celery Broker (DB 0 — `redis://localhost:6379/0`)

When a Flask view calls `run_job.delay(job_id)`, Celery serialises the function call as a JSON message and **pushes it into a Redis list** (a queue). The Celery worker process is blocking on a `BRPOP` command on that same list — when the message arrives, it pops it and executes the task function.

```
Flask view                Redis DB 0                  Celery Worker
   │                          │                             │
   │ LPUSH celery queue       │                             │
   │  {"task": "run_job",     │                             │
   │   "args": [42], ...}  ──►│                             │
   │                          │◄──── BRPOP (blocking) ──────│
   │                          │                             │
   │                          │──── return message ────────►│
   │                          │                             │ execute run_job(42)
```

Redis list key name example: `celery` (default queue), or task-specific queues if configured.

### Role 2: Celery Result Backend (DB 1 — `redis://localhost:6379/1`)

After a task finishes, Celery writes the return value (or exception) into Redis DB 1 under a key like `celery-task-meta-<task-uuid>`. This allows any process to call `AsyncResult(task_id).get()` to retrieve the result later. In this application the result backend is configured but results are not actively polled — the task updates the database directly instead.

### Role 3: Flask-SocketIO Message Queue (same URL as broker, DB 0)

When the Celery worker calls `socketio.emit("job_output", ...)`, it does not have a live WebSocket connection — it is a separate process. Flask-SocketIO solves this with a **Redis pubsub channel**:

- The Celery worker publishes the event to a Redis pubsub channel.
- The Flask process (which does hold the WebSocket connections) has a background thread permanently subscribed to that channel.
- When a message arrives on the channel, Flask-SocketIO reads it and forwards it to the correct connected WebSocket client.

This is configured in `create_app()`:
```python
socketio.init_app(
    app,
    async_mode="eventlet",
    message_queue=app.config["CELERY_BROKER_URL"],   # ← same Redis DB 0
)
```

The `message_queue` parameter tells Flask-SocketIO which Redis instance to use as the inter-process pubsub bus.

---

## 3. Startup: `run.py` and `celery_worker.py`

### `run.py` — Flask web server

```python
from app import create_app
from app.extensions import socketio

app = create_app()

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)
```

`socketio.run()` replaces Flask's `app.run()`. Internally it starts an **eventlet WSGI server** that can handle both HTTP and WebSocket connections on the same port. It also starts an internal background greenlet that subscribes to the Redis pubsub channel and relays incoming SocketIO events to connected browsers.

### `celery_worker.py` — Celery worker and beat

```python
import eventlet
eventlet.monkey_patch()   # ← MUST be first

from app import create_app
from app.extensions import celery

app = create_app()
app.app_context().push()   # ← keeps the context active for the entire process lifetime
```

**Why is `create_app()` called here too?**  
The Celery worker needs to access the database via SQLAlchemy, encrypt/decrypt credentials with the Fernet key, send emails via Flask-Mail, and emit SocketIO events. All of these require a Flask application context. By calling `create_app()` and immediately pushing its context, every task function runs as if it were inside a Flask request handler.

**Why `eventlet.monkey_patch()` first?**  
Eventlet patches Python's standard blocking I/O (sockets, threads, time.sleep) with non-blocking cooperative equivalents. If this runs after any networking library is imported, those imports will have already grabbed references to the original blocking functions and the patch will be incomplete, causing subtle deadlocks. This is why it is always the very first line.

---

## 4. Application Factory: `app/__init__.py`

The application is built by calling `create_app()`. This function is called by **all four processes** (Flask server, Celery worker, Celery beat, and test code). It always returns a fully configured Flask application object.

### Full sequence inside `create_app()`

```
create_app()
  │
  ├─ 1. Read FLASK_ENV → select config class
  │
  ├─ 2. app = Flask(__name__)
  │       app.config.from_object(selected_config)
  │
  ├─ 3. os.makedirs(PROJECTS_ROOT)     ← ensure Git checkout dir exists
  │
  ├─ 4. db.init_app(app)               ← bind SQLAlchemy to this app
  │      login_manager.init_app(app)   ← bind session auth
  │      mail.init_app(app)            ← bind SMTP sender
  │      jwt.init_app(app)             ← bind JWT for REST API
  │
  ├─ 5. socketio.init_app(app,
  │          async_mode="eventlet",
  │          message_queue=CELERY_BROKER_URL)   ← Redis pubsub bridge
  │
  ├─ 6. init_celery(app, celery)       ← point Celery at Redis + wrap tasks
  │
  ├─ 7. celery.conf.beat_schedule = {  ← define the "every minute" cron job
  │          tick_schedules: crontab(minute="*")
  │      }
  │
  ├─ 8. login_manager.user_loader      ← define how to re-load user from session cookie
  │
  ├─ 9. register 14 blueprints         ← all URL routes
  │
  ├─ 10. from . import sockets         ← register SocketIO event handlers
  │
  └─ 11. db.create_all()               ← create missing DB tables
          _bootstrap_admin()            ← create admin user if DB is empty
```

---

## 5. Configuration: `app/config.py`

All settings are read from environment variables (sourced from `.env` by `python-dotenv` on import):

```python
load_dotenv()   # reads .env into os.environ before any config class is instantiated
```

| Variable | Config Key | Used By | Default |
|---|---|---|---|
| `SECRET_KEY` | `SECRET_KEY` | Flask session signing, JWT | `"dev-insecure-key"` |
| `ENCRYPTION_KEY` | `ENCRYPTION_KEY` | Fernet credential encryption | (empty — must be set) |
| `DATABASE_URL` | `SQLALCHEMY_DATABASE_URI` | SQLAlchemy | `sqlite:///ansibletower.db` |
| `CELERY_BROKER_URL` | `CELERY_BROKER_URL` | Celery broker + SocketIO bus | `redis://localhost:6379/0` |
| `CELERY_RESULT_BACKEND` | `CELERY_RESULT_BACKEND` | Celery results | `redis://localhost:6379/1` |
| `PROJECTS_ROOT` | `PROJECTS_ROOT` | Git clone directory | `./projects` |
| `MAIL_SERVER` | `MAIL_SERVER` | Flask-Mail | `localhost` |

The `config_map` dict maps environment name strings to config classes:

```python
config_map = {
    "development": DevelopmentConfig,
    "production":  ProductionConfig,
    "default":     DevelopmentConfig,
}
```

---

## 6. Extensions: `app/extensions.py`

This file creates extension objects in **unbound** state — not attached to any Flask app:

```python
db           = SQLAlchemy()     # ORM / database
login_manager = LoginManager()  # session-based authentication
socketio     = SocketIO()       # WebSocket server + inter-process pubsub
mail         = Mail()           # SMTP email
jwt          = JWTManager()     # REST API JWT tokens
celery       = Celery(__name__) # background task queue
```

Why create them here without an app? Because many different modules need to import these objects (models import `db`, tasks import `celery` and `socketio`, views import `db`). If they were created inside `create_app()`, importing them would require importing `create_app` first, creating circular import chains. The pattern — create objects here, `.init_app(app)` later — breaks that cycle.

### `init_celery()` in detail

```python
def init_celery(app, celery_instance):
    celery_instance.conf.update(
        broker_url=app.config["CELERY_BROKER_URL"],        # Redis DB 0
        result_backend=app.config["CELERY_RESULT_BACKEND"],# Redis DB 1
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
    )

    class ContextTask(celery_instance.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():        # ← push Flask context
                return self.run(*args, **kwargs)

    celery_instance.Task = ContextTask    # ← replace base class for all tasks
    return celery_instance
```

`ContextTask` replaces Celery's default task base class. Now every `@celery.task` decorated function is automatically wrapped: before the function body runs, a Flask app context is pushed; after it finishes (or raises), the context is popped. This gives every task access to `db.session`, `current_app.config`, Flask-Mail, and everything else that depends on an active Flask app context.

---

## 7. Celery Internals — How Tasks Are Sent and Received

### Defining a task

```python
@celery.task(bind=True, name="tasks.run_job")
def run_job(self, job_id: int):
    ...
```

- `@celery.task` registers the function with Celery under the name `"tasks.run_job"`.
- `bind=True` gives the function access to `self` (the task instance), which is used to check for cancellation signals and retry logic.
- The `name=` parameter must be unique across all tasks and matches the string used in beat schedules.

### Sending a task (Flask view side)

```python
task = run_job.delay(job_id)      # enqueue immediately
# or equivalently:
task = run_job.apply_async(args=[job_id])
```

`delay()` is shorthand for `apply_async()`. What it does internally:

1. Serialises the call as a JSON message:
   ```json
   {
     "id": "a3f7c...",
     "task": "tasks.run_job",
     "args": [42],
     "kwargs": {},
     "retries": 0
   }
   ```
2. Calls `LPUSH celery <message>` on Redis DB 0.
3. Returns an `AsyncResult` object with the task UUID (`task.id`), which is stored in `job.celery_task_id` so the job can be cancelled later.

### Receiving a task (Celery worker side)

The worker runs `BRPOP celery 0` in a loop (blocking pop, no timeout). When Flask pushes a message, the worker pops it immediately, deserialises the JSON, looks up the task function by the `"task"` name field, and calls it. The `ContextTask.__call__` wrapper pushes the Flask app context first.

### Task result storage (Redis DB 1)

After `run_job` returns, Celery writes:
```
SET celery-task-meta-a3f7c... '{"status": "SUCCESS", "result": null, ...}'
```
This is not used by the application directly — the task writes job status to SQLite instead, which is more reliable and queryable.

---

## 8. Background Tasks

### 8a. `run_job` — Full Execution Flow

File: `app/tasks/job_tasks.py`

This is the most important task. It executes an Ansible playbook as a subprocess, streams output to the browser in real time, and handles credential decryption.

#### Full step-by-step

```
run_job(job_id)
  │
  ├─ 1. Load Job from DB
  │       job.status = "running"
  │       job.started_at = now
  │       db.commit()
  │       emit "running" line to SocketIO room
  │
  ├─ 2. Write inventory to temp file
  │       tempfile.NamedTemporaryFile("/tmp/at_inv_XXXX.ini")
  │       file content = tpl.inventory.content  (raw INI or YAML text)
  │       inv_file = path to temp file
  │
  ├─ 3. Decrypt credential (if any)
  │       cred.get_data()  ← calls Fernet.decrypt(encrypted_data)
  │
  │       if cred_type == "ssh_key":
  │           write private key → /tmp/at_key_XXXX.pem  (chmod 600)
  │           ANSIBLE_PRIVATE_KEY_FILE = key_file path
  │           ANSIBLE_REMOTE_USER = username from credential
  │
  │       if cred_type == "username_password":
  │           ANSIBLE_REMOTE_USER = username
  │           ANSIBLE_SSH_PASS = password
  │
  │       if cred_type == "vault_password":
  │           write vault password → /tmp/at_vault_XXXX.vault  (chmod 600)
  │           VAULT_PASSWORD_FILE = vault_file path  (consumed by _build_ansible_cmd)
  │
  ├─ 4. Build ansible-playbook command
  │       _build_ansible_cmd(tpl, inv_file, extra_env)
  │       Returns list e.g.:
  │       ["ansible-playbook",
  │        "/tmp/ansibletower-projects/project_1/site.yml",
  │        "-i", "/tmp/at_inv_XXXX.ini",
  │        "--become",
  │        "-vv",
  │        "--extra-vars", '{"env": "prod"}',
  │        "--vault-password-file", "/tmp/at_vault_XXXX.vault"]
  │
  ├─ 5. subprocess.Popen()
  │       proc = Popen(cmd,
  │                    stdout=PIPE, stderr=STDOUT,  ← merge stderr into stdout
  │                    env=extra_env,               ← modified copy of os.environ
  │                    text=True, bufsize=1)         ← line-buffered text mode
  │
  ├─ 6. Line-by-line streaming loop
  │       for line in iter(proc.stdout.readline, ""):
  │           output_lines.append(line)
  │           db.session.refresh(job)          ← re-read job row from DB
  │           if job.status == "cancelled":
  │               proc.terminate()             ← send SIGTERM to ansible-playbook
  │               break
  │           socketio.emit("job_output",      ← publish to Redis pubsub
  │               {"line": line},
  │               room="job:42",
  │               namespace="/jobs")
  │
  ├─ 7. proc.wait()  → get exit code
  │
  ├─ 8. Update Job in DB
  │       job.status = "success" if exit_code == 0 else "failed"
  │       job.output = "".join(output_lines)   ← full text saved for history
  │       job.exit_code = exit_code
  │       job.finished_at = now
  │       db.commit()
  │
  ├─ 9. socketio.emit("job_done", {status, exit_code}, room="job:42")
  │       → browser JavaScript reloads the page metadata section
  │
  ├─ 10. _dispatch_notifications(tpl, job)
  │        → send email or POST webhook if configured
  │
  └─ finally: delete all temp files (inv_file, key_file, vault_file)
              guarantees no secrets left on disk even if task crashes
```

#### The emit/Redis path in detail (step 6)

```
Celery Worker process                Redis pubsub             Flask process
       │                                  │                        │
       │ socketio.emit(                   │                        │
       │   "job_output",                  │                        │
       │   {"line": "TASK [...]"},        │                        │
       │   room="job:42",                 │                        │
       │   namespace="/jobs"              │                        │
       │ )                                │                        │
       │                                  │                        │
       │─── PUBLISH flask-socketio ──────►│                        │
       │         channel                  │◄── subscribed ─────────│
       │                                  │                        │
       │                                  │──── message ──────────►│
       │                                  │                        │ find WebSocket
       │                                  │                        │ clients in room
       │                                  │                        │ "job:42"
       │                                  │                        │─── WS frame ──►Browser
```

### 8b. `sync_project` — Git Sync

File: `app/tasks/project_tasks.py`

```python
@celery.task(bind=True, name="tasks.sync_project")
def sync_project(self, project_id: int):
    project.status = "syncing"
    db.commit()

    if os.path.isdir(project.local_path):
        repo = git.Repo(project.local_path)
        repo.remotes.origin.fetch()
        repo.git.checkout(project.branch)
        repo.remotes.origin.pull()
    else:
        git.Repo.clone_from(project.git_url, project.local_path, branch=project.branch)

    project.status = "ok"
    project.last_synced_at = now
    db.commit()
```

Triggered from `app/views/projects.py` when the user clicks "Sync":
```python
task = sync_project.delay(project.id)
```

The same Redis broker path is used — the message is pushed to the Celery queue and the worker clones or pulls the Git repository on disk. After success, `project.playbook_files()` can walk the cloned directory and find `.yml` files to populate the job template playbook dropdown.

### 8c. `tick_schedules` — Cron Scheduler

File: `app/tasks/scheduler.py`

Celery Beat calls this task every minute (configured in `create_app()`). It does not use Redis for anything except being dispatched as a regular Celery task itself.

```python
@celery.task(name="tasks.tick_schedules")
def tick_schedules():
    now = datetime.utcnow()
    schedules = Schedule.query.filter_by(enabled=True).all()

    for sched in schedules:
        cron = croniter(sched.cron_expression, sched.last_run_at or (now - 1 minute))
        next_run = cron.get_next(datetime)
        sched.next_run_at = cron.get_next(datetime)

        if next_run <= now:                        # cron expression was due
            job = Job(template_id=sched.job_template_id, status="pending")
            db.session.add(job)
            db.session.flush()                     # get job.id without committing
            task = run_job.delay(job.id)           # push to Redis broker
            job.celery_task_id = task.id
            sched.last_run_at = now
            db.session.commit()
```

**How Celery Beat works with Redis:**  
Celery Beat is a separate scheduler process. It does not execute tasks itself — it only reads its internal schedule and calls `.delay()` at the right time, which pushes messages into Redis. The Celery worker then picks those up and runs them.

```
Celery Beat                Redis DB 0               Celery Worker
  (every minute)               │                         │
  tick_schedules.delay() ─────►│◄── BRPOP ───────────────│
                                │──── return msg ────────►│
                                │                         │ tick_schedules()
                                │                         │   run_job.delay(42) ──►│ (same queue)
                                │◄────────────────────────│
                                │──── return msg ────────►│
                                │                         │ run_job(42)
```

---

## 9. WebSockets and Real-Time Output

### 9a. How Flask-SocketIO Uses Redis as a Message Bus

This is the key architectural piece that makes live output streaming work across process boundaries.

**The problem:** The Celery worker process runs `ansible-playbook` and reads its output line by line. The browser is connected via WebSocket to the Flask process. These are two different OS processes — they share no memory. How does a line produced by the Celery worker reach the browser?

**The solution:** Redis pubsub acts as a message bus.

```
                 ┌─────────────────────────────────────────────┐
                 │                   REDIS                      │
                 │                                              │
                 │  Pubsub channel: "flask-socketio.<hash>"     │
                 │                                              │
                 └──────────────────┬──────────────────────────┘
                                    │
              PUBLISH               │              SUBSCRIBE
       (from Celery worker)         │         (from Flask process)
                                    │
┌─────────────────────┐             │        ┌──────────────────────────────┐
│  Celery Worker      │             │        │  Flask process               │
│                     │  publish ──►│        │                              │
│  socketio.emit(     │             │        │  background greenlet         │
│    "job_output",    │             │◄───────│  (started by socketio.run()) │
│    {"line": "..."}  │             │        │  reads from pubsub channel   │
│    room="job:42"    │             │        │  → finds room "job:42"       │
│  )                  │             │        │  → sends WS frame to clients │
└─────────────────────┘             │        └──────────────────────────────┘
```

**The `message_queue` config:**

```python
socketio.init_app(
    app,
    async_mode="eventlet",
    message_queue="redis://localhost:6379/0",  # ← enables inter-process pubsub
)
```

When `message_queue` is set, Flask-SocketIO uses the `kombu` library internally to subscribe to the Redis channel. Every call to `socketio.emit()` from any process (Flask or Celery) serialises the event and publishes it on that channel. The Flask server process is the only one with live WebSocket connections, so it is the only one that actually delivers events to browsers.

### 9b. SocketIO Rooms

File: `app/sockets.py`

```python
@socketio.on("join_job", namespace="/jobs")
def on_join_job(data):
    join_room(f"job:{data['job_id']}")

@socketio.on("leave_job", namespace="/jobs")
def on_leave_job(data):
    leave_room(f"job:{data['job_id']}")
```

When a user opens `/jobs/42`, the browser JavaScript executes:
```javascript
const socket = io("/jobs");
socket.emit("join_job", {job_id: 42});
```

`join_room("job:42")` tells Flask-SocketIO to associate this WebSocket connection with the room named `"job:42"`. Any `socketio.emit(..., room="job:42")` call — whether from Flask or from the Celery worker via Redis pubsub — will be delivered only to connections in that room.

Multiple users watching the same job all join the same room and all receive the same output stream simultaneously.

---

## 10. Database Models

File: `app/models/`

All models inherit from `db.Model` (SQLAlchemy declarative base). SQLAlchemy maps class attributes to database columns and translates Python operations into SQL.

### `User` — `app/models/user.py`

```python
class User(db.Model, UserMixin):
    id            = Column(Integer, primary_key=True)
    username      = Column(String(80), unique=True, nullable=False)
    email         = Column(String(120), unique=True)
    password_hash = Column(String(256))
    role          = Column(String(20), default="viewer")  # admin/operator/viewer
    is_active     = Column(Boolean, default=True)
    api_token     = Column(String(64), unique=True)
```

- `UserMixin` provides `is_authenticated`, `is_active`, `get_id()` methods that Flask-Login requires.
- `set_password(raw)` calls `werkzeug.security.generate_password_hash(raw)` — bcrypt by default.
- `check_password(raw)` calls `werkzeug.security.check_password_hash(hash, raw)`.
- `generate_api_token()` creates a 32-byte random hex token for REST API access.

### `Credential` — `app/models/credential.py`

```python
class Credential(db.Model):
    encrypted_data = Column(Text)   # Fernet ciphertext — never plaintext

    def set_data(self, data: dict):
        from cryptography.fernet import Fernet
        key = current_app.config["ENCRYPTION_KEY"]
        f = Fernet(key)
        self.encrypted_data = f.encrypt(json.dumps(data).encode()).decode()

    def get_data(self) -> dict:
        from cryptography.fernet import Fernet
        key = current_app.config["ENCRYPTION_KEY"]
        f = Fernet(key)
        return json.loads(f.decrypt(self.encrypted_data.encode()))
```

The credential payload (SSH private key, password, vault password) is **never stored in plaintext**. It is always encrypted with a Fernet symmetric key before writing to the database, and decrypted only at the moment the Celery task needs it to run the playbook.

### `Job` — `app/models/job.py`

```python
class Job(db.Model):
    status         = Column(String(20), default="pending")
    #  pending → running → success / failed / cancelled
    started_at     = Column(DateTime)
    finished_at    = Column(DateTime)
    output         = Column(Text)             # full ansible-playbook stdout
    exit_code      = Column(Integer)
    celery_task_id = Column(String(64))       # used for cancellation
    launched_by_id = Column(Integer, ForeignKey("users.id"))
    template_id    = Column(Integer, ForeignKey("job_templates.id"))
```

`celery_task_id` is the UUID returned by `run_job.delay(job.id).id`. It is stored so that cancellation can call `celery.control.revoke(celery_task_id, terminate=True)`.

### `Schedule` — `app/models/schedule.py`

```python
class Schedule(db.Model):
    cron_expression = Column(String(100))   # e.g. "0 2 * * *"
    enabled         = Column(Boolean, default=True)
    last_run_at     = Column(DateTime)
    next_run_at     = Column(DateTime)
    job_template_id = Column(Integer, ForeignKey("job_templates.id"))
```

`tick_schedules` reads all rows where `enabled=True` and uses `croniter` to compute whether the expression was due since `last_run_at`.

---

## 11. Views / HTTP Request Handlers

File: `app/views/`

Each file defines a Flask Blueprint. A Blueprint is a collection of route functions that Flask merges into its URL map when registered.

### Request lifecycle

```
Browser sends HTTP request
    │
    ▼
Flask URL router matches path → selects view function
    │
    ▼
Decorators run (outermost first):
    @login_required   → check session cookie → load User from DB
    @operator_required → check user.role
    │
    ▼
View function body runs:
    query DB via SQLAlchemy
    render Jinja2 template
    or: call Celery task via .delay()
    │
    ▼
Return Response (HTML, JSON, or redirect)
```

### How Flask-Login knows who the user is

`login_manager.user_loader` is a callback registered in `create_app()`:

```python
@login_manager.user_loader
def load_user(user_id):
    from app.models.user import User
    return User.query.get(int(user_id))
```

On every request, Flask-Login reads the signed session cookie, extracts the user ID, calls `load_user(id)`, and stores the result in `current_user`. This is a **database query on every request** — it keeps `current_user` fresh (picks up role changes, deactivations, etc.).

---

## 12. Decorators and RBAC

File: `app/decorators.py`

```python
def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapped
    return decorator

operator_required = role_required("admin", "operator")
admin_required    = role_required("admin")
```

These decorators wrap view functions. When stacked with `@login_required` the execution order is:

```
@login_required       → runs first: checks session → loads user
@operator_required    → runs second: checks role
def view():           → runs last: actual business logic
```

If either check fails, an HTTP error is returned immediately and the view body never runs.

---

## 13. REST API (JWT)

File: `app/api/v1/`

The REST API is designed for scripts and external integrations. It uses JWT (JSON Web Tokens) instead of session cookies.

### Token acquisition

```
POST /api/v1/auth/token
Body: {"username": "admin", "password": "..."}

Response: {"access_token": "eyJhbGciOiJIUzI1NiIsInR5..."}
```

Internally: verify credentials → `create_access_token(identity=user.id)` → Flask-JWT-Extended signs a JWT with `SECRET_KEY` and returns it.

### Using the token

```
GET /api/v1/jobs/
Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5...
```

On each request `@jwt_required()` verifies the signature and expiry. `get_jwt_identity()` returns the user ID from the token payload. The token never touches Redis — it is verified locally using the same `SECRET_KEY`.

---

## 14. Job Cancellation

File: `app/views/jobs.py`

```python
@jobs_bp.route("/<int:job_id>/cancel", methods=["POST"])
@operator_required
def cancel(job_id):
    job = Job.query.get_or_404(job_id)
    if job.status in ("pending", "running"):
        if job.celery_task_id:
            celery.control.revoke(job.celery_task_id, terminate=True)
        job.status = "cancelled"
        db.session.commit()
```

`celery.control.revoke(task_id, terminate=True)` broadcasts a control message to the Celery worker via Redis:

```
Flask view                 Redis                   Celery Worker
   │                          │                         │
   │ celery.control.revoke()  │                         │
   │ ─── PUBLISH control ────►│◄── subscribed ──────────│
   │     {revoke: task_id}    │──── notify ────────────►│
   │                          │                     if task running:
   │                          │                       proc.terminate()
   │                          │                     mark task as revoked
```

Additionally, the `run_job` task itself polls the database on every output line:
```python
db.session.refresh(job)
if job.status == "cancelled":
    proc.terminate()
    break
```

This two-pronged approach ensures cancellation works even if the Celery control channel is slow — setting `job.status = "cancelled"` in the DB is the guaranteed path.

---

## 15. Notification Dispatch

File: `app/tasks/job_tasks.py` — `_dispatch_notifications()`

After a job finishes, if `tpl.notifications_enabled` is True, the task queries all `Notification` rows linked to the template and dispatches them based on `on_success` / `on_failure` flags.

```python
for notif in tpl.notifications.all():
    trigger = (job.status == "success" and notif.on_success) or \
              (job.status == "failed"  and notif.on_failure)
    if not trigger:
        continue

    if notif.notif_type == "email":
        msg = Message(subject=..., recipients=[...], body=...)
        mail.send(msg)                    # Flask-Mail → SMTP server

    elif notif.notif_type == "webhook":
        requests.post(url, json={         # HTTP POST to external URL
            "job_id": ...,
            "status": ...,
            "exit_code": ...,
        }, timeout=10)
```

Errors in notification dispatch are silently caught — a misconfigured SMTP server does not fail the job.

---

## 16. Data Flow Diagrams

### Diagram A: Full job execution flow across all processes

```
  User (Browser)                Flask                Redis               Celery Worker
       │                          │                    │                       │
       │ POST /templates/1/launch │                    │                       │
       │─────────────────────────►│                    │                       │
       │                          │ INSERT Job(pending)│                       │
       │                          │ run_job.delay(42) ─┼─ LPUSH task msg ─────►│
       │                          │ ← AsyncResult.id   │                       │
       │ 302 → /jobs/42           │                    │                       │
       │◄─────────────────────────│                    │◄── BRPOP ─────────────│
       │                          │                    │──── pop task msg ─────►│
       │ GET /jobs/42             │                    │                       │ ContextTask.__call__
       │─────────────────────────►│                    │                       │ push app context
       │ ← HTML (xterm.js loaded) │                    │                       │ run_job(42)
       │◄─────────────────────────│                    │                       │
       │                          │                    │                       │ job.status = running
       │ WS connect /jobs         │                    │                       │ write inv tempfile
       │─────────────────────────►│                    │                       │ decrypt credential
       │ emit join_job(42)        │                    │                       │ Popen(ansible-playbook)
       │─────────────────────────►│                    │                       │
       │                          │ join_room("job:42")│                       │
       │                          │                    │                       │ for each output line:
       │                          │                    │◄─ PUBLISH job_output ─│
       │                          │◄── subscribe ──────│                       │
       │◄── WS job_output ────────│                    │                       │
       │ (xterm.js prints line)   │                    │                       │
       │                          │                    │                       │ ... more lines ...
       │                          │                    │◄─ PUBLISH job_done ───│
       │◄── WS job_done ──────────│                    │                       │
       │ (page refreshes stats)   │                    │                       │ job.status = success
       │                          │                    │                       │ delete temp files
```

### Diagram B: Redis key/channel usage summary

```
Redis DB 0  (redis://localhost:6379/0)
├── LIST  "celery"                    ← Celery task queue (broker)
│             ├── run_job messages
│             ├── sync_project messages
│             └── tick_schedules messages
│
└── PUBSUB channel "flask-socketio.<hash>"
              ├── job_output events (published by Celery worker)
              └── job_done events   (published by Celery worker)

Redis DB 1  (redis://localhost:6379/1)
└── STRING "celery-task-meta-<uuid>"  ← task result storage (result backend)

Redis (all DBs)
└── various Celery control channels   ← celery.control.revoke() broadcasts
```

### Diagram C: Celery Beat scheduling loop

```
Celery Beat process
  │
  every 60 seconds:
  │
  ├─ tick_schedules.delay()
  │    └─ LPUSH celery task_message → Redis DB 0
  │
  └─ Celery Worker picks it up:
       tick_schedules():
         for each enabled Schedule:
           if cron_expression is due:
             run_job.delay(job_id)  → LPUSH celery → Redis DB 0
             ↓
           Celery Worker picks up run_job:
             execute ansible-playbook subprocess
             stream output → Redis pubsub → Flask → Browser
```
