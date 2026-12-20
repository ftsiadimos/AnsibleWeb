# Ansible Lighthouse

A self-hosted web application that mirrors the core functionality of Ansible Tower / AWX.  
Run Ansible playbooks from Git repositories through a browser UI with live terminal output, job history, workflow templates, scheduling, encrypted credentials, RBAC, per-user dark/light theme selection, and a REST API.

![Ansible Lighthouse Screenshot](mis/image.png)

Project website: [Ansible Lighthouse](https://ftsiadimos.github.io/AnsibleWeb/)

---

## Index
- [ User Step By Step Guide](doc/user_step_by_step_guide.md)
- [Services Required](#services-required)
  - [Redis](#1-redis)
  - [Flask Web Server](#2-flask-web-server)
  - [Celery Worker](#3-celery-worker)
  - [Celery Beat](#4-celery-beat-scheduler)
- [Quick Start](#quick-start)
- [Docker Compose Quick Start](#docker-compose-quick-start)
- [Updating the Docker Deployment](#updating-the-docker-deployment)
- [Job Template Extra Variables](#job-template-extra-variables)
- [Workflow Templates](#workflow-templates)
  - [Workflow variable passing](#workflow-variable-passing)
- [Job Template Target Selection](#job-template-target-selection)
- [Satellite / Foreman Host Sync](#satellite--foreman-host-sync)
- [Settings Backup & Restore](#settings-backup--restore)
- [Docker Compose Uninstall](#docker-compose-uninstall-remove-stack)
- [Installation Script](#installation-script)
- [Service Summary](#service-summary)
- [Environment Variables](#environment-variables)
- [REST API](#rest-api)
- [Tech Stack](#tech-stack)
- [Contributing](#contributing)

---

## Services Required

Ansible Lighthouse depends on **four processes** that must all be running at the same time.

### 1. Redis

**Why:** Redis acts as the message broker between the Flask web server and the Celery workers. Every time you launch a job or trigger a Git sync, Flask drops a task message into Redis. Celery picks it up and executes it. Redis also stores task results. Without Redis, no background jobs will run.

**Start:**
```bash
redis-server
```

Default address: `redis://localhost:6379`  
Configured via `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND` in `.env`.

---

### 2. Flask Web Server

**Why:** This is the main application — it serves the browser UI, handles all HTTP requests (login, CRUD forms, job launches), exposes the REST API (`/api/v1/`), and manages WebSocket connections for live job output. It uses **eventlet** for async WebSocket support via Flask-SocketIO.

**Start:**
```bash
source .venv/bin/activate.fish
python run.py
```

Access at: `http://localhost:5000`  
Default login: `admin / admin` (created automatically on first run).

> **Important:** Do not start the app with `flask run` for this project.  
> `flask run` uses Werkzeug, which does not provide the eventlet Socket.IO
> server required for WebSocket live output.

---

### 3. Celery Worker

**Why:** Celery runs all background tasks that would block the web server if run inline:

- **`run_job`** — executes `ansible-playbook`, streams output line-by-line to the browser via WebSocket, handles credential decryption, writes temp inventory/key files, and dispatches notifications on completion.
- **`sync_project`** — clones or pulls a Git repository into the local projects directory.

Without the worker, launching a job or syncing a project will create the database record but nothing will ever execute.

**Start (in a separate terminal):**
```bash
source .venv/bin/activate.fish
CELERY_WORKER=1 celery -A celery_worker.celery worker --loglevel=info
```

---

### 4. Celery Beat (Scheduler)

**Why:** Celery Beat is the periodic task scheduler. Every minute it runs a task (`tick_schedules`) that checks the `schedules` table for any enabled schedules whose cron expression is due, and enqueues a `run_job` task for them automatically. Without Beat, scheduled jobs will never fire — you can still launch jobs manually, but automation won't work.

**Start (in a separate terminal):**
```bash
source .venv/bin/activate.fish
CELERY_WORKER=1 celery -A celery_worker.celery beat --loglevel=info
```

---

## Quick Start

```bash
# 1. Clone and set up
cd newidea
python3 -m venv .venv
source .venv/bin/activate.fish
pip install -r requirements.txt

# 2. Configure environment
cp .env.example .env
# Edit .env — at minimum set SECRET_KEY and ENCRYPTION_KEY
# Generate a Fernet key:
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# 3. Start all services (four separate terminals)
redis-server                                                      # Terminal 1
python run.py                                                     # Terminal 2
CELERY_WORKER=1 celery -A celery_worker.celery worker --loglevel=info  # Terminal 3
CELERY_WORKER=1 celery -A celery_worker.celery beat   --loglevel=info  # Terminal 4
```

## Docker Compose Quick Start

```bash
# 1. Configure environment
cp .env.example .env
# Edit .env (at minimum: SECRET_KEY, ENCRYPTION_KEY, POSTGRES_PASSWORD)

# 2. Pull the published GHCR image and start all services
docker compose pull
docker compose up -d

# 3. Check status and logs
docker compose ps
docker compose logs -f web celery-worker
```

App URL: `http://localhost:1111`

For local development and source-build testing, use the build override instead:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml build
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d
```

This builds `ansibleweb:local` for the web, Celery worker, and Celery beat
instead of using the GHCR image.

To install a specific released version instead of `latest`, set
`ANSIBLEWEB_TAG` in `.env`:

```bash
# Add this line to .env (replace 3.0.1 with the desired release)
ANSIBLEWEB_TAG=3.0.1
docker compose pull
docker compose up -d
```

The compose stack uses
`ghcr.io/ftsiadimos/ansibleweb:${ANSIBLEWEB_TAG:-latest}` for the web,
Celery worker, and Celery beat services. PostgreSQL and Redis remain separate
container services.

If the GHCR package is private, authenticate before pulling:

```bash
echo "$TOKEN_GITHUB" | docker login ghcr.io -u YOUR_GITHUB_USERNAME --password-stdin
docker compose pull
```

## Updating the Docker Deployment

The PostgreSQL and Redis containers use named Docker volumes. Updating the application
containers does not delete database or uploaded/project data.

1. Take a PostgreSQL backup before upgrading:

```bash
mkdir -p backups
docker compose exec -T postgres \
  pg_dump -U ansibletower -d ansibletower --format=custom \
  > backups/ansibletower-$(date +%Y%m%d-%H%M%S).dump
```

2. Download an application settings backup from the running app:
   - sign in as an administrator
   - open **Profile**
   - use **App Settings Backup**
   - download the JSON backup

The application backup contains projects, inventories, credentials, Satellite
sync settings, job history retention settings, job templates, workflow templates,
and schedules. Store it separately and securely because credential data and
Satellite passwords are included.

3. Pull the latest application images and recreate the application containers:

```bash
docker compose pull web celery-worker celery-beat
docker compose up -d web celery-worker celery-beat
```

4. Verify that the containers are healthy and check the startup logs:

```bash
docker compose ps
docker compose logs --tail=200 web celery-worker celery-beat
```

Do not use `docker compose down -v` during an update. The `-v` option removes the
named volumes, including `postgres_data`, and permanently deletes the database,
Redis data, and project data.

The application runs `db.create_all()` and lightweight schema updates whenever
Web starts. Missing tables and supported existing-column updates are applied
without deleting existing database rows. Renames, column type changes, removed
columns, and complex data conversions may require an explicit migration. Check
the release notes before upgrading, and restore the PostgreSQL backup if the
migration fails.

To keep the same database while upgrading only the application image, use the
commands above. To upgrade PostgreSQL itself between major versions, such as
PostgreSQL 15 to 16, use a PostgreSQL dump/restore or `pg_upgrade`; changing only
the `postgres` image is not sufficient.

---

## Job Template Extra Variables

## Workflow Templates

Use the **Workflows** tab to chain multiple Job Templates into a single run, similar to Ansible Tower / AWX workflow templates.

- each workflow runs **stages** sequentially
- each stage can launch one or many Job Templates in parallel
- on step failure, choose whether to stop the workflow or continue to the next step
- every workflow run keeps a run log and links to the generated jobs

### Workflow variable passing

- At launch, you can provide initial workflow variables as JSON.
- In Job Template **Extra Variables**, reference workflow vars with Jinja:
  - `{{ workflow.env }}`
  - `{{ workflow.target_host }}`
- A job can export variables for later stages by printing a line in output:
  - `WORKFLOW_EXPORT_JSON: {"next_host":"web02","deploy_ok":true}`
- Exported vars are merged into workflow context and become available to following stages.

## Job Template Target Selection

When creating or editing a Job Template, you can choose where to run the playbook:

- all hosts in the selected inventory
- one or multiple host groups
- one or multiple hosts
- a custom Ansible limit expression

The selected target is applied through `ansible-playbook --limit`.

## Satellite / Foreman Host Sync

Use the **Satellite Sync** tab in the left menu to import host groups and hosts from a Red Hat Satellite / Foreman server API.

- Provide the Satellite/Foreman base URL, API username/password, and target inventory name.
- You can save the URL, username, password (encrypted), SSL option, inventory name, and sync options to reuse them on the next sync.
- The app fetches `/api/hostgroups` and `/api/hosts`, then builds an Ansible inventory with:
  - `[all]` hosts
  - one section per host group
  - parent/child group relationships when available
- Optional sync behavior:
  - include host IP as `ansible_host`
  - include basic host facts as host variables
- If the inventory exists, it is updated; otherwise a new one is created.

## Settings Backup & Restore

Operators can open **Profile** and use **App Settings Backup** to:

- download a JSON backup of:
  - Projects
  - Inventories
  - Credentials
  - Satellite Sync settings (including saved password)
  - Job history retention setting
  - Job Templates
  - Workflow Templates
  - Schedules
- restore a previously exported backup JSON

Restore behavior:

- existing records are updated by name (templates use name + project)
- missing records are created when dependencies exist
- entries with missing dependencies or invalid data are skipped

> **Security warning:** backup files contain sensitive credential data and Satellite passwords.
> Store and transfer them securely.

In **Job Templates**, enter extra variables as a valid JSON object. Both property
names and string values must use double quotes.

Single package:

```json
{"packages": "nginx"}
```

Multiple packages:

```json
{"packages": ["nginx", "curl", "git"]}
```

Mixed variable types:

```json
{
  "packages": ["nginx", "curl"],
  "service_state": "started",
  "http_port": 8080,
  "enable_firewall": true
}
```

These values are passed to `ansible-playbook` through `--extra-vars` and can be
referenced in a playbook with normal Jinja syntax, for example
`name: "{{ packages }}"`.

Invalid JSON such as `{"packages": nginx}` is rejected because the string value
must be written as `"nginx"`.

---

## Docker Compose Uninstall (Remove Stack)

Use the following commands when you want to fully remove the Docker deployment.

```bash
# Stop and remove containers + network
docker compose down

# Remove containers + network + named volumes (DB, Redis, projects data)
docker compose down -v

# Optional: also remove images built by this compose project
docker compose down -v --rmi local

# Optional: remove orphan containers if any exist
docker compose down --remove-orphans
```

> **Warning:** `docker compose down -v` permanently deletes PostgreSQL, Redis, and
> cloned projects data stored in compose volumes.

## Installation Script

The project includes `install.sh` as a convenience script for RHEL/CentOS systems. It can install required system packages, create a Python virtual environment, install Python dependencies, generate a `.env` file, and create systemd service units for Flask, Celery worker, and Celery beat.

Run the script as root with:

```bash
sudo ./install.sh install
```

This script is optional; you can also set up the app manually using the commands above.

---

## Service Summary

| Service | Command | Required for |
|---|---|---|
| **Redis** | `redis-server` | All background jobs (broker + result store) |
| **Flask** | `python run.py` | Web UI, REST API, WebSocket live output |
| **Celery Worker** | `CELERY_WORKER=1 celery -A celery_worker.celery worker` | Running playbooks, Git syncs, notifications |
| **Celery Beat** | `CELERY_WORKER=1 celery -A celery_worker.celery beat` | Scheduled / automatic job execution |

---

## Environment Variables

| Variable | Description |
|---|---|
| `SECRET_KEY` | Flask session secret — set to a long random string in production |
| `ENCRYPTION_KEY` | Fernet key used to encrypt stored credentials — generate once, never change |
| `DATABASE_URL` | SQLAlchemy DB URL (default: SQLite file `ansibletower.db`) |
| `CELERY_BROKER_URL` | Redis URL for Celery broker (default: `redis://localhost:6379/0`) |
| `CELERY_RESULT_BACKEND` | Redis URL for Celery results (default: `redis://localhost:6379/1`) |
| `ANSIBLE_SSH_COMMON_ARGS` | SSH options for Ansible connections (default auto-accepts first-seen host keys in containers) |
| `PROJECTS_ROOT` | Directory where Git repositories are cloned |
| `MAIL_SERVER` | SMTP server for email notifications |
| `ADMIN_USERNAME` | Username of the bootstrap admin (created on first run only) |
| `ADMIN_PASSWORD` | Password of the bootstrap admin |
| `JOB_HISTORY_LIMIT` | Default max completed jobs to keep before old history is auto-pruned (default: `500`) |

---

## REST API

Authenticate first to get a JWT token, then use it as a Bearer token:

```bash
# Get token
curl -X POST http://localhost:5000/api/v1/auth/token \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin"}'

# Launch a job
curl -X POST http://localhost:5000/api/v1/jobs/ \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"template_id": 1}'

# List recent jobs
curl http://localhost:5000/api/v1/jobs/ \
  -H "Authorization: Bearer <token>"

# Trigger a project sync
curl -X POST http://localhost:5000/api/v1/projects/1/sync \
  -H "Authorization: Bearer <token>"
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| Web framework | Flask 3, Flask-SQLAlchemy, Flask-Login |
| Real-time output | Flask-SocketIO (eventlet) + xterm.js |
| Background jobs | Celery 5 |
| Message broker | Redis |
| Scheduling | Celery Beat + croniter |
| Git integration | GitPython |
| Credential encryption | cryptography (Fernet) |
| REST auth | Flask-JWT-Extended |
| Email notifications | Flask-Mail |
| Database | SQLite (default) — switchable to PostgreSQL/MySQL via `DATABASE_URL` |
| Frontend | Bootstrap 5, Chart.js, xterm.js |

## Contributing

Feel free to collaborate on the project. It is still under development.


