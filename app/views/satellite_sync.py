import re
from datetime import datetime

import requests
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.decorators import operator_required
from app.extensions import db
from app.models import Inventory, SatelliteSyncSetting

satellite_sync_bp = Blueprint("satellite_sync", __name__, url_prefix="/satellite-sync")


def _sanitize_group_name(name: str) -> str:
    sanitized = re.sub(r"[^A-Za-z0-9_]", "_", name.strip())
    if not sanitized:
        return "ungrouped"
    if sanitized[0].isdigit():
        return f"group_{sanitized}"
    return sanitized


def _fetch_paginated_results(session: requests.Session, base_url: str, endpoint: str) -> list:
    page = 1
    per_page = 100
    results = []

    while True:
        response = session.get(
            f"{base_url}/api/{endpoint}",
            params={"page": page, "per_page": per_page},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()

        page_results = payload.get("results")
        if not isinstance(page_results, list):
            raise RuntimeError(f"Unexpected response format from /api/{endpoint}.")

        results.extend(page_results)

        subtotal = payload.get("subtotal")
        if not isinstance(subtotal, int):
            break
        if len(results) >= subtotal:
            break
        page += 1

    return results


def _format_inventory_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if value is None:
        return ""
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _host_fact_vars(host: dict) -> list:
    vars_list = []
    reported = host.get("reported_data") or {}

    def add_var(key, val):
        if val in (None, ""):
            return
        vars_list.append(f"{key}={_format_inventory_value(val)}")

    add_var("foreman_hostgroup", host.get("hostgroup_title") or host.get("hostgroup_name"))
    add_var("foreman_operatingsystem", host.get("operatingsystem_name"))
    add_var("foreman_kernel_version", reported.get("kernel_version"))
    add_var("foreman_ram_mb", reported.get("ram"))
    add_var("foreman_cores", reported.get("cores"))
    add_var("foreman_uptime_seconds", host.get("uptime_seconds"))
    return vars_list


def _build_inventory_content(groups: list, hosts: list, include_host_ip: bool, sync_host_facts: bool) -> str:
    hosts_by_group = {}
    all_hosts = {}
    children = {}
    title_to_group_key = {}

    for group in groups:
        title = group.get("title") or group.get("name") or ""
        if not title:
            continue
        parts = [part.strip() for part in title.split("/") if part.strip()]
        if not parts:
            continue

        path_parts = []
        group_keys = []
        for part in parts:
            path_parts.append(part)
            group_key = _sanitize_group_name("_".join(path_parts))
            group_keys.append(group_key)
            hosts_by_group.setdefault(group_key, set())

        title_to_group_key[title] = group_keys[-1]

        for idx, group_key in enumerate(group_keys):
            if idx > 0:
                parent = group_keys[idx - 1]
                children.setdefault(parent, set()).add(group_key)

    hosts_by_group.setdefault("ungrouped", set())

    for host in hosts:
        host_name = host.get("name")
        if not host_name:
            continue

        host_params = []
        if include_host_ip and host.get("ip"):
            host_params.append(f"ansible_host={_format_inventory_value(host['ip'])}")
        if sync_host_facts:
            host_params.extend(_host_fact_vars(host))

        all_hosts[host_name] = " ".join(host_params).strip()

        host_group_title = host.get("hostgroup_title")
        host_group_name = host.get("hostgroup_name")
        if host_group_title and host_group_title in title_to_group_key:
            group_key = title_to_group_key[host_group_title]
        elif host_group_title:
            group_key = _sanitize_group_name("_".join(part.strip() for part in host_group_title.split("/") if part.strip()))
        elif host_group_name:
            group_key = _sanitize_group_name(host_group_name)
        else:
            group_key = "ungrouped"
        hosts_by_group.setdefault(group_key, set()).add(host_name)

    lines = ["# Synced from Satellite/Foreman API", f"# Updated: {datetime.utcnow().isoformat()}Z", ""]
    lines.append("[all]")
    if all_hosts:
        for host_name in sorted(all_hosts):
            suffix = all_hosts[host_name]
            lines.append(f"{host_name} {suffix}".rstrip())
    else:
        lines.append("# No hosts found")
    lines.append("")

    for group_name in sorted(hosts_by_group):
        lines.append(f"[{group_name}]")
        group_hosts = sorted(hosts_by_group[group_name])
        if group_hosts:
            lines.extend(group_hosts)
        else:
            lines.append("# no hosts")
        lines.append("")

    for parent_group in sorted(children):
        lines.append(f"[{parent_group}:children]")
        lines.extend(sorted(children[parent_group]))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


@satellite_sync_bp.route("/", methods=["GET", "POST"])
@login_required
@operator_required
def index():
    setting = SatelliteSyncSetting.query.first()

    if request.method == "POST":
        base_url = request.form.get("base_url", "").strip().rstrip("/")
        username = request.form.get("username", "").strip()
        submitted_password = request.form.get("password", "")
        inventory_name = request.form.get("inventory_name", "").strip()
        verify_ssl = request.form.get("verify_ssl") == "on"
        include_host_ip = request.form.get("include_host_ip") == "on"
        sync_host_facts = request.form.get("sync_host_facts") == "on"
        save_settings = request.form.get("save_settings") == "on"

        if setting is None:
            setting = SatelliteSyncSetting()

        password = submitted_password
        if not password:
            try:
                password = setting.get_password()
            except RuntimeError as exc:
                flash(str(exc), "danger")
                return render_template("satellite_sync/index.html", setting=setting)

        if not base_url or not username or not inventory_name:
            flash("Base URL, username, and inventory name are required.", "danger")
            return render_template("satellite_sync/index.html", setting=setting)
        if not password:
            flash("Password is required for Satellite sync.", "danger")
            return render_template("satellite_sync/index.html", setting=setting)

        if save_settings:
            try:
                setting.base_url = base_url
                setting.username = username
                setting.inventory_name = inventory_name
                setting.verify_ssl = verify_ssl
                setting.include_host_ip = include_host_ip
                setting.sync_host_facts = sync_host_facts
                if submitted_password:
                    setting.set_password(submitted_password)
                if setting.id is None:
                    db.session.add(setting)
                db.session.commit()
            except RuntimeError as exc:
                flash(str(exc), "danger")
                return render_template("satellite_sync/index.html", setting=setting)

        session = requests.Session()
        session.auth = (username, password)
        session.verify = verify_ssl
        session.headers.update({"Accept": "application/json"})

        try:
            groups = _fetch_paginated_results(session, base_url, "hostgroups")
            hosts = _fetch_paginated_results(session, base_url, "hosts")
            content = _build_inventory_content(
                groups,
                hosts,
                include_host_ip=include_host_ip,
                sync_host_facts=sync_host_facts,
            )

            inventory = Inventory.query.filter_by(name=inventory_name).first()
            if inventory is None:
                inventory = Inventory(
                    name=inventory_name,
                    description="Synced from Satellite/Foreman API",
                    content=content,
                )
                db.session.add(inventory)
            else:
                inventory.content = content
                if not inventory.description:
                    inventory.description = "Synced from Satellite/Foreman API"

            db.session.commit()
        except requests.HTTPError as exc:
            response_text = exc.response.text[:500] if exc.response is not None else ""
            flash(f"Satellite API error: {exc}. {response_text}", "danger")
            return render_template("satellite_sync/index.html", setting=setting)
        except requests.exceptions.SSLError:
            flash(
                "TLS/SSL verification failed for the Satellite/Foreman URL. "
                "If you use an internal or self-signed certificate, uncheck "
                "'Verify SSL certificate' or configure a trusted CA chain.",
                "danger",
            )
            return render_template("satellite_sync/index.html", setting=setting)
        except requests.RequestException as exc:
            flash(f"Could not connect to Satellite/Foreman API: {exc}", "danger")
            return render_template("satellite_sync/index.html", setting=setting)
        except RuntimeError as exc:
            flash(str(exc), "danger")
            return render_template("satellite_sync/index.html", setting=setting)

        flash(
            f"Satellite sync complete: {len(hosts)} hosts and {len(groups)} groups imported into '{inventory_name}'.",
            "success",
        )
        return redirect(url_for("inventories.edit", inv_id=inventory.id))

    return render_template("satellite_sync/index.html", setting=setting)
