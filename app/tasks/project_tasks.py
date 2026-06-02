import os
import shutil
import signal
from datetime import datetime
from contextlib import contextmanager

import git
from git.exc import GitCommandError
from app.extensions import celery, db
from app.models import Project


class TimeoutError(Exception):
    """Raised when a Git operation times out."""
    pass


def timeout_handler(signum, frame):
    raise TimeoutError("Git operation timed out")


@contextmanager
def git_timeout(seconds=30):
    """Context manager to add timeout to Git operations."""
    signal.signal(signal.SIGALRM, timeout_handler)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)


@celery.task(bind=True, name="tasks.sync_project")
def sync_project(self, project_id: int):
    project = Project.query.get(project_id)
    if not project:
        return

    project.status = "syncing"
    project.sync_error = None
    db.session.commit()

    git_env = {
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "echo",
        "GIT_HTTP_CONNECT_TIMEOUT": "10",
        "GIT_HTTP_LOW_SPEED_LIMIT": "1000",
        "GIT_HTTP_LOW_SPEED_TIME": "30",
    }

    try:
        os.makedirs(os.path.dirname(project.local_path), exist_ok=True)

        if os.path.isdir(project.local_path):
            repo = git.Repo(project.local_path)
            with repo.git.custom_environment(**git_env):
                origin = repo.remotes.origin
                
                # Fetch with timeout
                try:
                    with git_timeout(60):
                        origin.fetch()
                except TimeoutError:
                    raise Exception("Git fetch operation timed out (60s)")
                
                # Checkout branch with timeout
                try:
                    with git_timeout(30):
                        repo.git.checkout(project.branch)
                except TimeoutError:
                    raise Exception("Git checkout operation timed out (30s)")
                
                # Pull with timeout (rebase to avoid merge conflicts)
                try:
                    with git_timeout(60):
                        origin.pull(rebase=True)
                except GitCommandError as e:
                    # If pull fails due to merge conflicts, force reset to origin
                    repo.git.reset("--hard", f"origin/{project.branch}")
                except TimeoutError:
                    raise Exception("Git pull operation timed out (60s)")
        else:
            # Clone with timeout
            try:
                with git_timeout(120):
                    git.Repo.clone_from(
                        project.git_url,
                        project.local_path,
                        branch=project.branch,
                        env=git_env,
                    )
            except TimeoutError:
                raise Exception("Git clone operation timed out (120s)")

        project.status = "ok"
        project.last_synced_at = datetime.utcnow()
        db.session.commit()

    except Exception as exc:
        project.status = "failed"
        project.sync_error = str(exc)
        db.session.commit()
        raise
