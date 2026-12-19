import io
import json
import os
from datetime import datetime

from flask import Blueprint, render_template, redirect, url_for, flash, request, send_file, current_app
from flask_login import login_required, current_user
from app.extensions import db
from app.models import User, JobTemplate, Project, Inventory, Credential, SatelliteSyncSetting, Schedule
from app.models.credential import CREDENTIAL_TYPES
from app.decorators import admin_required

users_bp = Blueprint("users", __name__, url_prefix="/users")

ROLES = ["admin", "operator", "viewer"]


@users_bp.route("/")
@login_required
@admin_required
def index():
    users = User.query.order_by(User.username).all()
    return render_template("users/index.html", users=users)


@users_bp.route("/new", methods=["GET", "POST"])
@login_required
@admin_required
def create():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "viewer")

        if not username or not email or not password:
            flash("Username, email, and password are required.", "danger")
            return render_template("users/form.html", user=None, roles=ROLES)

        if User.query.filter(
            (User.username == username) | (User.email == email)
        ).first():
            flash("Username or email already exists.", "danger")
            return render_template("users/form.html", user=None, roles=ROLES)

        user = User(username=username, email=email, role=role)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash(f"User '{username}' created.", "success")
        return redirect(url_for("users.index"))

    return render_template("users/form.html", user=None, roles=ROLES)


@users_bp.route("/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
@admin_required
def edit(user_id):
    user = User.query.get_or_404(user_id)
    if request.method == "POST":
        user.email = request.form.get("email", user.email).strip()
        user.role = request.form.get("role", user.role)
        new_password = request.form.get("password", "")
        if new_password:
            user.set_password(new_password)
        db.session.commit()
        flash(f"User '{user.username}' updated.", "success")
        return redirect(url_for("users.index"))
    return render_template("users/form.html", user=user, roles=ROLES)


@users_bp.route("/<int:user_id>/toggle", methods=["POST"])
@login_required
@admin_required
def toggle_active(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You cannot deactivate your own account.", "danger")
    else:
        user.is_active = not user.is_active
        db.session.commit()
        state = "activated" if user.is_active else "deactivated"
        flash(f"User '{user.username}' {state}.", "info")
    return redirect(url_for("users.index"))


@users_bp.route("/profile")
@login_required
def profile():
    return render_template("users/profile.html", user=current_user)


@users_bp.route("/profile/token", methods=["POST"])
@login_required
def regenerate_token():
    token = current_user.generate_api_token()
    db.session.commit()
    flash(f"New API token generated: {token}", "success")
    return redirect(url_for("users.profile"))


def _default_project_local_path(name):
    root = current_app.config.get("PROJECTS_ROOT", "").strip()
    if not root:
        return ""
    return os.path.join(root, f"project_{name.replace(' ', '_').lower()}")


def _serialize_settings_backup():
    setting = SatelliteSyncSetting.query.first()
    projects = Project.query.order_by(Project.name, Project.id).all()
    inventories = Inventory.query.order_by(Inventory.name, Inventory.id).all()
    credentials = Credential.query.order_by(Credential.name, Credential.id).all()
    templates = JobTemplate.query.order_by(JobTemplate.name, JobTemplate.id).all()
    schedules = Schedule.query.order_by(Schedule.name, Schedule.id).all()

    return {
        "version": 1,
        "exported_at": datetime.utcnow().isoformat() + "Z",
        "data": {
            "projects": [
                {
                    "name": project.name,
                    "description": project.description or "",
                    "git_url": project.git_url,
                    "branch": project.branch or "main",
                    "local_path": project.local_path or "",
                }
                for project in projects
            ],
            "inventories": [
                {
                    "name": inventory.name,
                    "description": inventory.description or "",
                    "content": inventory.content or "",
                }
                for inventory in inventories
            ],
            "credentials": [
                {
                    "name": credential.name,
                    "description": credential.description or "",
                    "cred_type": credential.cred_type,
                    "payload": credential.get_data(),
                }
                for credential in credentials
            ],
            "satellite_sync": (
                {
                    "base_url": setting.base_url,
                    "username": setting.username,
                    "password": setting.get_password(),
                    "inventory_name": setting.inventory_name,
                    "verify_ssl": bool(setting.verify_ssl),
                    "include_host_ip": bool(setting.include_host_ip),
                    "sync_host_facts": bool(setting.sync_host_facts),
                }
                if setting
                else None
            ),
            "job_templates": [
                {
                    "name": tpl.name,
                    "description": tpl.description or "",
                    "project_name": tpl.project.name if tpl.project else "",
                    "inventory_name": tpl.inventory.name if tpl.inventory else "",
                    "credential_name": tpl.credential.name if tpl.credential else None,
                    "playbook": tpl.playbook,
                    "target_limit": tpl.target_limit or "",
                    "extra_vars_raw": tpl.extra_vars_raw or "{}",
                    "verbosity": int(tpl.verbosity or 0),
                    "become": bool(tpl.become),
                    "notifications_enabled": bool(tpl.notifications_enabled),
                }
                for tpl in templates
            ],
            "schedules": [
                {
                    "name": schedule.name,
                    "job_template_name": schedule.job_template.name if schedule.job_template else "",
                    "project_name": (
                        schedule.job_template.project.name
                        if schedule.job_template and schedule.job_template.project
                        else ""
                    ),
                    "cron_expression": schedule.cron_expression,
                    "enabled": bool(schedule.enabled),
                }
                for schedule in schedules
            ],
        },
    }


def _coerce_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return default


def _coerce_text(value, default=""):
    if value is None:
        return default
    return str(value).strip()


@users_bp.route("/profile/settings-backup", methods=["GET"])
@login_required
def download_settings_backup():
    if not current_user.is_operator:
        flash("Only operators can export app settings.", "danger")
        return redirect(url_for("users.profile"))

    try:
        payload = _serialize_settings_backup()
    except RuntimeError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("users.profile"))

    content = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    filename = f"ansible-lighthouse-settings-backup-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.json"

    return send_file(
        io.BytesIO(content),
        mimetype="application/json",
        as_attachment=True,
        download_name=filename,
    )


@users_bp.route("/profile/settings-restore", methods=["POST"])
@login_required
def restore_settings_backup():
    if not current_user.is_operator:
        flash("Only operators can restore app settings.", "danger")
        return redirect(url_for("users.profile"))

    backup_file = request.files.get("settings_backup_file")
    if backup_file is None or not backup_file.filename:
        flash("Choose a backup JSON file to restore.", "danger")
        return redirect(url_for("users.profile"))

    try:
        raw_payload = json.load(backup_file.stream)
    except json.JSONDecodeError as exc:
        flash(f"Invalid JSON backup file: {exc.msg}.", "danger")
        return redirect(url_for("users.profile"))

    if not isinstance(raw_payload, dict):
        flash("Invalid backup file format.", "danger")
        return redirect(url_for("users.profile"))

    data = raw_payload.get("data")
    if not isinstance(data, dict):
        flash("Backup file is missing the 'data' object.", "danger")
        return redirect(url_for("users.profile"))

    projects_data = data.get("projects") or []
    inventories_data = data.get("inventories") or []
    credentials_data = data.get("credentials") or []
    satellite_data = data.get("satellite_sync")
    templates_data = data.get("job_templates") or []
    schedules_data = data.get("schedules") or []

    if not isinstance(projects_data, list):
        flash("Backup file contains an invalid 'projects' section.", "danger")
        return redirect(url_for("users.profile"))
    if not isinstance(inventories_data, list):
        flash("Backup file contains an invalid 'inventories' section.", "danger")
        return redirect(url_for("users.profile"))
    if not isinstance(credentials_data, list):
        flash("Backup file contains an invalid 'credentials' section.", "danger")
        return redirect(url_for("users.profile"))
    if not isinstance(templates_data, list):
        flash("Backup file contains an invalid 'job_templates' section.", "danger")
        return redirect(url_for("users.profile"))
    if not isinstance(schedules_data, list):
        flash("Backup file contains an invalid 'schedules' section.", "danger")
        return redirect(url_for("users.profile"))

    counts = {
        "projects": {"created": 0, "updated": 0, "skipped": 0},
        "inventories": {"created": 0, "updated": 0, "skipped": 0},
        "credentials": {"created": 0, "updated": 0, "skipped": 0},
        "templates": {"created": 0, "updated": 0, "skipped": 0},
        "schedules": {"created": 0, "updated": 0, "skipped": 0},
    }

    try:
        for item in projects_data:
            if not isinstance(item, dict):
                counts["projects"]["skipped"] += 1
                continue
            name = _coerce_text(item.get("name"))
            git_url = _coerce_text(item.get("git_url"))
            if not name or not git_url:
                counts["projects"]["skipped"] += 1
                continue

            project = Project.query.filter_by(name=name).first()
            is_new = project is None
            if is_new:
                project = Project(name=name, git_url=git_url)
                db.session.add(project)

            project.description = _coerce_text(item.get("description"))
            project.git_url = git_url
            project.branch = _coerce_text(item.get("branch"), default="main") or "main"
            project.local_path = _coerce_text(item.get("local_path")) or _default_project_local_path(name)

            counts["projects"]["created" if is_new else "updated"] += 1

        for item in inventories_data:
            if not isinstance(item, dict):
                counts["inventories"]["skipped"] += 1
                continue
            name = _coerce_text(item.get("name"))
            if not name:
                counts["inventories"]["skipped"] += 1
                continue

            inventory = Inventory.query.filter_by(name=name).first()
            is_new = inventory is None
            if is_new:
                inventory = Inventory(name=name)
                db.session.add(inventory)

            inventory.description = _coerce_text(item.get("description"))
            inventory.content = str(item.get("content", "[all]\n"))
            counts["inventories"]["created" if is_new else "updated"] += 1

        for item in credentials_data:
            if not isinstance(item, dict):
                counts["credentials"]["skipped"] += 1
                continue

            name = _coerce_text(item.get("name"))
            cred_type = _coerce_text(item.get("cred_type"))
            payload = item.get("payload")
            if not name or cred_type not in CREDENTIAL_TYPES or not isinstance(payload, dict):
                counts["credentials"]["skipped"] += 1
                continue

            credential = Credential.query.filter_by(name=name).first()
            is_new = credential is None
            if is_new:
                credential = Credential(name=name, cred_type=cred_type)
                db.session.add(credential)
            else:
                credential.cred_type = cred_type

            credential.description = _coerce_text(item.get("description"))
            credential.set_data(payload)
            counts["credentials"]["created" if is_new else "updated"] += 1

        satellite_restored = False
        if satellite_data is not None:
            if not isinstance(satellite_data, dict):
                flash("Backup file contains an invalid 'satellite_sync' section.", "danger")
                db.session.rollback()
                return redirect(url_for("users.profile"))
            setting = SatelliteSyncSetting.query.first()
            if setting is None:
                setting = SatelliteSyncSetting()
                db.session.add(setting)

            setting.base_url = _coerce_text(satellite_data.get("base_url"))
            setting.username = _coerce_text(satellite_data.get("username"))
            setting.inventory_name = _coerce_text(
                satellite_data.get("inventory_name"),
                default=setting.inventory_name or "Satellite Inventory",
            ) or "Satellite Inventory"
            setting.verify_ssl = _coerce_bool(satellite_data.get("verify_ssl"), default=True)
            setting.include_host_ip = _coerce_bool(satellite_data.get("include_host_ip"), default=False)
            setting.sync_host_facts = _coerce_bool(satellite_data.get("sync_host_facts"), default=False)
            if "password" in satellite_data:
                setting.set_password(str(satellite_data.get("password", "")))
            satellite_restored = True

        for item in templates_data:
            if not isinstance(item, dict):
                counts["templates"]["skipped"] += 1
                continue

            name = _coerce_text(item.get("name"))
            project_name = _coerce_text(item.get("project_name"))
            inventory_name = _coerce_text(item.get("inventory_name"))
            playbook = _coerce_text(item.get("playbook"))
            if not name or not project_name or not inventory_name or not playbook:
                counts["templates"]["skipped"] += 1
                continue

            project = Project.query.filter_by(name=project_name).first()
            inventory = Inventory.query.filter_by(name=inventory_name).first()
            if project is None or inventory is None:
                counts["templates"]["skipped"] += 1
                continue

            credential_name = _coerce_text(item.get("credential_name"))
            credential = None
            if credential_name:
                credential = Credential.query.filter_by(name=credential_name).first()
                if credential is None:
                    counts["templates"]["skipped"] += 1
                    continue

            try:
                verbosity = int(item.get("verbosity", 0))
            except (TypeError, ValueError):
                counts["templates"]["skipped"] += 1
                continue
            if verbosity < 0 or verbosity > 4:
                counts["templates"]["skipped"] += 1
                continue

            try:
                parsed_extra_vars = JobTemplate.parse_extra_vars(item.get("extra_vars_raw", "{}"))
            except ValueError:
                counts["templates"]["skipped"] += 1
                continue

            tpl = JobTemplate.query.filter_by(name=name, project_id=project.id).first()
            is_new = tpl is None
            if is_new:
                tpl = JobTemplate(name=name, project_id=project.id, playbook=playbook, inventory_id=inventory.id)
                db.session.add(tpl)

            tpl.description = _coerce_text(item.get("description"))
            tpl.project_id = project.id
            tpl.playbook = playbook
            tpl.inventory_id = inventory.id
            tpl.credential_id = credential.id if credential else None
            tpl.target_limit = _coerce_text(item.get("target_limit"))
            tpl.extra_vars_raw = json.dumps(parsed_extra_vars, indent=2)
            tpl.verbosity = verbosity
            tpl.become = _coerce_bool(item.get("become"), default=False)
            tpl.notifications_enabled = _coerce_bool(item.get("notifications_enabled"), default=False)
            counts["templates"]["created" if is_new else "updated"] += 1

        for item in schedules_data:
            if not isinstance(item, dict):
                counts["schedules"]["skipped"] += 1
                continue

            name = _coerce_text(item.get("name"))
            template_name = _coerce_text(item.get("job_template_name"))
            project_name = _coerce_text(item.get("project_name"))
            cron_expression = _coerce_text(item.get("cron_expression"))
            if not name or not template_name or not project_name or not cron_expression:
                counts["schedules"]["skipped"] += 1
                continue

            project = Project.query.filter_by(name=project_name).first()
            if project is None:
                counts["schedules"]["skipped"] += 1
                continue

            template = JobTemplate.query.filter_by(name=template_name, project_id=project.id).first()
            if template is None:
                counts["schedules"]["skipped"] += 1
                continue

            schedule = Schedule.query.filter_by(name=name, job_template_id=template.id).first()
            is_new = schedule is None
            if is_new:
                schedule = Schedule(name=name, job_template_id=template.id, cron_expression=cron_expression)
                db.session.add(schedule)

            schedule.job_template_id = template.id
            schedule.cron_expression = cron_expression
            schedule.enabled = _coerce_bool(item.get("enabled"), default=True)
            counts["schedules"]["created" if is_new else "updated"] += 1

        db.session.commit()
    except RuntimeError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect(url_for("users.profile"))

    total_skipped = sum(entity["skipped"] for entity in counts.values())
    satellite_note = "Satellite sync settings restored. " if satellite_restored else ""
    skip_note = (
        f"{total_skipped} entries were skipped because of invalid data or missing dependencies."
        if total_skipped
        else ""
    )
    flash(
        f"{satellite_note}"
        f"Projects: {counts['projects']['created']} created, {counts['projects']['updated']} updated. "
        f"Inventories: {counts['inventories']['created']} created, {counts['inventories']['updated']} updated. "
        f"Credentials: {counts['credentials']['created']} created, {counts['credentials']['updated']} updated. "
        f"Job templates: {counts['templates']['created']} created, {counts['templates']['updated']} updated. "
        f"Schedules: {counts['schedules']['created']} created, {counts['schedules']['updated']} updated. "
        f"{skip_note}".strip(),
        "warning" if total_skipped else "success",
    )
    return redirect(url_for("users.profile"))
