# Code Walkthrough — How AnsibleTower Works

This document traces the full execution path of the application, starting from the entry point and following the code through every major layer: startup, HTTP requests, background jobs, scheduling, and real-time output.

---

## 1. Entry Point — `run.py`

```
run.py
```

This is the file you execute to start the web server:

```python
from app import create_app
from app.extensions import socketio

app = create_app()

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True)
```

**What happens here:**

1. `create_app()` is imported from the `app` package (`app/__init__.py`) and called. It builds and configures the entire Flask application and returns it.
2. The app is handed to `socketio.run()` instead of Flask's built-in `app.run()`. This is required because Flask-SocketIO needs to control the underlying async networking layer (eventlet) to handle WebSocket connections alongside normal HTTP traffic.
3. The server listens on all network interfaces (`0.0.0.0`) on port `5000`.

---

## 2. The App Factory — `app/__init__.py`

The `create_app()` function is the heart of the application. Nothing works until this runs. It follows the **Application Factory Pattern** — the app object is not created at import time but built fresh when `create_app()` is called. This makes testing and multiple configurations possible.

### Step-by-step inside `create_app()`

#### 2a. Eventlet monkey-patching

```python
import eventlet
eventlet.monkey_patch()
```

This runs at the very top of the file, before anything else. Eventlet replaces Python's standard blocking I/O functions (sockets, threads, file I/O) with non-blocking cooperative versions. This is what allows a single Python process to handle many WebSocket connections at once without threading. It **must** happen before any other imports that touch networking.

#### 2b. Config loading

```python
app = Flask(__name__)
app.config.from_object(config_map.get(config_name, config_map["default"]))
```

The config class is selected based on the `FLASK_ENV` environment variable (`development` or `production`). The selected class from `app/config.py` is loaded into `app.config`, which makes all settings available throughout the application as `current_app.config["SETTING_NAME"]`.

#### 2c. Extension initialisation

```python
db.init_app(app)
login_manager.init_app(app)
mail.init_app(app)
jwt.init_app(app)
socketio.init_app(app, async_mode="eventlet", message_queue=...)
init_celery(app, celery)
```

Each extension is bound to the Flask app here. They are defined as bare objects in `app/extensions.py` with no app attached — this is intentional and called the **Application Factory Extension Pattern**. Binding them here (not at import time) allows them to be imported from `extensions.py` anywhere in the codebase without causing circular imports.

The `message_queue` argument to `socketio.init_app()` points at Redis. This is what allows the Celery worker process (a completely separate process) to emit WebSocket events to browser clients that are connected to the Flask process.

#### 2d. `init_celery()` — `app/extensions.py`

```python
def init_celery(app, celery_instance):
    celery_instance.conf.update(broker_url=..., result_backend=...)

    class ContextTask(celery_instance.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery_instance.Task = ContextTask
```

This wires Celery to Redis and does something important: it wraps every Celery task in a Flask **application context**. Without this, tasks running in the Celery worker process would crash the moment they tried to access the database or any Flask extension, because those extensions require an active app context to function. `ContextTask` automatically pushes one every time a task runs.

#### 2e. Celery Beat schedule

```python
celery.conf.beat_schedule = {
    "tick-schedules-every-minute": {
        "task": "tasks.tick_schedules",
        "schedule": crontab(minute="*"),
    },
}
```

This tells Celery Beat to call the `tick_schedules` task once per minute. That task reads the `schedules` table in the database and fires jobs whose cron expression is due.

#### 2f. Blueprint registration

All URL routes are organised into **Blueprints** — one per resource. Each blueprint is a self-contained group of routes, registered here:

```python
for bp in [auth_bp, dashboard_bp, projects_bp, ...]:
    app.register_blueprint(bp)
```

Flask merges all blueprints into one unified URL map. After this point, `GET /projects/` is handled by `projects_bp`, `GET /jobs/` by `jobs_bp`, `POST /api/v1/jobs/` by `api_jobs_bp`, and so on.

#### 2g. Database bootstrap

```python
with app.app_context():
    db.create_all()
    _bootstrap_admin(app)
```

`db.create_all()` inspects all imported SQLAlchemy model classes and creates any missing database tables. On first run this creates all 8 tables. On subsequent runs it does nothing (it does not alter existing tables).

`_bootstrap_admin()` checks whether any users exist. If the `users` table is empty, it creates the first admin user from `ADMIN_USERNAME` / `ADMIN_PASSWORD` in `.env`.

---

## 3. Configuration — `app/config.py`

```
app/config.py
```

All settings come from environment variables (loaded from `.env` via `python-dotenv`). The `Config` base class defines defaults; `DevelopmentConfig` and `ProductionConfig` override them. Key settings:

| Setting | Purpose |
|---|---|
| `SECRET_KEY` | Signs Flask sessions and cookies |
| `ENCRYPTION_KEY` | Fernet key for encrypting stored credentials |
| `SQLALCHEMY_DATABASE_URI` | Database connection string |
| `CELERY_BROKER_URL` | Redis address for Celery task queue |
| `PROJECTS_ROOT` | Filesystem directory where Git repos are cloned |

---

## 4. Extensions — `app/extensions.py`

```
app/extensions.py
```

This file creates all extension objects in a detached state (no app bound yet):

```python
db = SQLAlchemy()        # ORM — talks to SQLite
login_manager = LoginManager()  # session-based auth
socketio = SocketIO()    # WebSocket server
mail = Mail()            # SMTP email sender
jwt = JWTManager()       # REST API JWT tokens
celery = Celery(__name__) # background task queue
```

They are imported from here throughout the codebase. Binding them to the app happens later in `create_app()`.

---

## 5. Database Models — `app/models/`

```
app/models/
├── user.py
├── project.py
├── inventory.py
├── credential.py
├── job_template.py
├── job.py
├── schedule.py
└── notification.py
```

Each file defines a SQLAlchemy model class. A model class maps directly to a database table. Flask-SQLAlchemy uses these class definitions to create tables and to translate Python objects into SQL queries.

### Key models explained

**`User`** (`app/models/user.py`)  
Stores login credentials (password stored as a bcrypt hash, never plaintext), role (`admin`, `operator`, `viewer`), and an optional API token for REST access. Implements `UserMixin` which gives it the `is_authenticated`, `is_active` properties that Flask-Login requires.

**`Credential`** (`app/models/credential.py`)  
Stores SSH keys, passwords, and vault passwords encrypted with Fernet symmetric encryption. The raw secret is never stored — only the Fernet-encrypted ciphertext. `set_data(dict)` encrypts and stores; `get_data()` decrypts and returns. The encryption key comes from `ENCRYPTION_KEY` in `.env`.

**`Job`** (`app/models/job.py`)  
A single execution of a job template. Tracks status (`pending → running → success/failed/cancelled`), timestamps, exit code, full text output, and the Celery task ID so the job can be cancelled by revoking the task.

**`Schedule`** (`app/models/schedule.py`)  
Links a job template to a cron expression. The `tick_schedules` task reads these rows every minute and fires jobs when due.

---

## 6. Views (HTTP Handlers) — `app/views/`

```
app/views/
├── auth.py        → /login, /logout
├── dashboard.py   → /
├── projects.py    → /projects/*
├── inventories.py → /inventories/*
├── credentials.py → /credentials/*
├── templates.py   → /templates/*
├── jobs.py        → /jobs/*
├── schedules.py   → /schedules/*
├── notifications.py → /notifications/*
└── users.py       → /users/*
```

Each file is a Flask Blueprint. A Blueprint is a collection of route functions grouped under a common URL prefix. They are imported in `app/__init__.py` and registered on the app.

### How a typical view works — job launch example

File: `app/views/templates.py`, route `POST /templates/<id>/launch`

```python
@templates_bp.route("/<int:tpl_id>/launch", methods=["POST"])
@login_required
@operator_required
def launch(tpl_id):
    tpl = JobTemplate.query.get_or_404(tpl_id)      # 1. load template from DB
    job = Job(template_id=tpl.id, status="pending",  # 2. create Job row
              launched_by_id=current_user.id)
    db.session.add(job)
    db.session.commit()
    task = run_job.delay(job.id)                     # 3. enqueue Celery task
    job.celery_task_id = task.id                     # 4. save task ID for cancellation
    db.session.commit()
    return redirect(url_for("jobs.detail", job_id=job.id))  # 5. redirect to job page
```

**Decorators:**
- `@login_required` — Flask-Login redirects unauthenticated users to `/login`.
- `@operator_required` — custom decorator in `app/decorators.py` that checks `current_user.role` and returns HTTP 403 if the user is only a viewer.

**`run_job.delay(job.id)`** — this does not run the playbook here. It serialises the task call as a JSON message and drops it into Redis. The Celery worker picks it up asynchronously.

### Authentication flow — `app/views/auth.py`

1. Browser POSTs username + password to `/login`.
2. The view queries the `users` table for the username.
3. If found and active, `werkzeug.security.check_password_hash` verifies the password against the stored hash.
4. `flask_login.login_user(user)` writes the user's ID into the encrypted session cookie.
5. On every subsequent request, Flask-Login reads the cookie and calls the `@login_manager.user_loader` callback (defined in `create_app()`) which re-loads the User object from the database. This makes `current_user` available in every view and template.

### Access control — `app/decorators.py`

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

These decorators are stacked on top of view functions. They run before the view body and short-circuit with an HTTP error if the user lacks the required role.

---

## 7. REST API — `app/api/v1/`

```
app/api/v1/
├── auth.py      → POST /api/v1/auth/token
├── jobs.py      → GET/POST /api/v1/jobs/
├── projects.py  → GET /api/v1/projects/, POST .../sync
└── templates.py → GET /api/v1/templates/
```

The REST API uses JWT (JSON Web Tokens) instead of session cookies — suitable for scripts and external tools.

**Token flow:**
1. Client POSTs username + password to `/api/v1/auth/token`.
2. The view verifies credentials and calls `flask_jwt_extended.create_access_token(identity=user.id)`.
3. JWT signs the token with `SECRET_KEY` and returns it.
4. Client includes `Authorization: Bearer <token>` on all subsequent requests.
5. `@jwt_required()` decorator on each API route decodes and verifies the token. `get_jwt_identity()` returns the user ID.

---

## 8. Background Tasks — `app/tasks/`

```
app/tasks/
├── job_tasks.py      → run_job()
├── project_tasks.py  → sync_project()
└── scheduler.py      → tick_schedules()
```

These are Celery tasks — functions decorated with `@celery.task` that run inside the Celery worker process, completely separate from Flask.

### `run_job(job_id)` — `app/tasks/job_tasks.py`

This is the most complex piece of the application. Here is the full sequence:

```
Job status: pending → running
    │
    ├─ 1. Write inventory content to a temp file  (/tmp/at_inv_XXXX.ini)
    │
    ├─ 2. Decrypt credential (Fernet) → write SSH key or vault password
    │      to a temp file with permissions 600
    │
    ├─ 3. Build ansible-playbook CLI command:
    │      ["ansible-playbook", "/path/to/playbook.yml",
    │       "-i", "/tmp/at_inv_XXXX.ini",
    │       "--become", "-vv", "--extra-vars", "{...}"]
    │
    ├─ 4. subprocess.Popen() — starts ansible-playbook as a child process
    │      stdout + stderr merged into one stream
    │
    ├─ 5. Line-by-line loop:
    │      for line in proc.stdout:
    │          socketio.emit("job_output", line, room="job:<id>")
    │          check if job was cancelled → proc.terminate() if so
    │
    ├─ 6. proc.wait() → collect exit code
    │
    ├─ 7. Write full output + exit code + timestamps to Job row in DB
    │      status = "success" if exit_code == 0 else "failed"
    │
    ├─ 8. socketio.emit("job_done", {status, exit_code})
    │      → browser reloads to show final metadata
    │
    └─ 9. Dispatch notifications (email / webhook) if enabled
           finally: delete all temp files
```

**Why `socketio.emit()` works from a Celery worker:**  
The Celery worker is a separate process with no browser connections. When it calls `socketio.emit()`, Flask-SocketIO serialises the message and pushes it into Redis (the `message_queue`). The Flask web process has a background thread watching Redis; when a new message arrives it forwards it to the correct WebSocket room (`job:<id>`), which the browser is subscribed to.

### `sync_project(project_id)` — `app/tasks/project_tasks.py`

```python
if os.path.isdir(project.local_path):
    repo = git.Repo(project.local_path)
    repo.remotes.origin.pull()
else:
    git.Repo.clone_from(project.git_url, project.local_path, branch=project.branch)
```

Uses **GitPython** to either clone a fresh repo or pull the latest commits. Updates `project.status` to `"ok"` or `"failed"` depending on outcome.

### `tick_schedules()` — `app/tasks/scheduler.py`

Called every minute by Celery Beat. For each enabled schedule it uses **croniter** to evaluate whether the cron expression was due since the last run:

```python
cron = croniter(sched.cron_expression, sched.last_run_at)
next_run = cron.get_next(datetime)
if next_run <= now:
    run_job.delay(job.id)  # enqueue the job
    sched.last_run_at = now
```

---

## 9. WebSocket Events — `app/sockets.py`

```
app/sockets.py
```

```python
@socketio.on("join_job", namespace="/jobs")
def on_join_job(data):
    join_room(f"job:{data['job_id']}")
```

When a browser opens a job detail page, the JavaScript calls `socket.emit("join_job", {job_id: 42})`. This handler runs on the server and places the client's WebSocket connection into the room `"job:42"`. All `socketio.emit("job_output", ..., room="job:42")` calls from the Celery worker then reach exactly that client and no others.

---

## 10. Templates (HTML) — `app/templates/`

All HTML is rendered by Jinja2, Flask's built-in templating engine.

- `base.html` — the root layout: Bootstrap 5 sidebar, flash message rendering, all CDN script tags. Every other template extends it with `{% extends "base.html" %}`.
- `{% block content %}` — each child template fills this block with its own HTML.
- `{% block extra_scripts %}` — child templates that need custom JavaScript (e.g. the job detail page with xterm.js) put it here so it loads after all base scripts.

---

## 11. Celery Worker Entry Point — `celery_worker.py`

```python
import eventlet
eventlet.monkey_patch()

from app import create_app
from app.extensions import celery

app = create_app()
app.app_context().push()
```

When you run `celery -A celery_worker.celery worker`, Celery imports this module and finds the `celery` object. `create_app()` is called here too — the worker needs the same configuration, the same database connection, and the same `ContextTask` wrapper as the Flask process. The `app_context().push()` ensures the context stays active for the lifetime of the worker process.

---

## Full Request Lifecycle — Example: Launching a Job

```
Browser                  Flask (run.py)             Redis            Celery Worker
   │                          │                        │                   │
   │  POST /templates/1/launch│                        │                   │
   │─────────────────────────>│                        │                   │
   │                          │ create Job(status=pending)                 │
   │                          │ db.commit()            │                   │
   │                          │ run_job.delay(job_id) ─┼──► push task msg  │
   │                          │                        │    into Redis      │
   │  HTTP 302 → /jobs/1      │                        │                   │
   │<─────────────────────────│                        │                   │
   │                          │                        │  ◄── pick up msg ─│
   │  GET /jobs/1             │                        │                   │
   │─────────────────────────>│                        │   run_job(job_id)  │
   │  HTML (xterm.js page)    │                        │   status=running   │
   │<─────────────────────────│                        │   ansible-playbook │
   │                          │                        │   subprocess start │
   │  WS: join_job(1)         │                        │                   │
   │─────────────────────────>│                        │                   │
   │                          │                        │  emit job_output ─►│──► Redis pubsub
   │  WS: job_output (line)   │◄───────────────────────┼────────────────────│
   │<─────────────────────────│                        │                   │
   │  ... more lines ...      │                        │                   │
   │  WS: job_done {success}  │◄───────────────────────┼────────────────────│
   │<─────────────────────────│                        │                   │
   │  page reload             │                        │                   │
```
