from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required
from sqlalchemy.exc import IntegrityError
from app.extensions import db
from app.models import Inventory
from app.decorators import operator_required

inventories_bp = Blueprint("inventories", __name__, url_prefix="/inventories")


def _extract_inventory_targets(content: str):
    groups = set()
    hosts = set()
    current_section_kind = "group"

    for raw_line in (content or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue

        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            if not section:
                continue
            section_parts = section.split(":", 1)
            group_name = section_parts[0].strip()
            current_section_kind = section_parts[1].strip().lower() if len(section_parts) == 2 else "group"
            if group_name and group_name.lower() != "all":
                groups.add(group_name)
            continue

        name = line.split()[0].strip()
        if not name or name.startswith("["):
            continue

        if current_section_kind == "children":
            groups.add(name)
            continue
        if current_section_kind == "vars":
            continue
        hosts.add(name)

    return sorted(groups), sorted(hosts)


@inventories_bp.route("/")
@login_required
def index():
    inventories = Inventory.query.order_by(Inventory.name).all()
    return render_template("inventories/index.html", inventories=inventories)


@inventories_bp.route("/new", methods=["GET", "POST"])
@login_required
@operator_required
def create():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()
        content = request.form.get("content", "[all]\n")

        if not name:
            flash("Name is required.", "danger")
            return render_template("inventories/form.html", inventory=None)

        inv = Inventory(name=name, description=description, content=content)
        db.session.add(inv)
        db.session.commit()
        flash(f"Inventory '{name}' created.", "success")
        return redirect(url_for("inventories.index"))

    return render_template("inventories/form.html", inventory=None)


@inventories_bp.route("/<int:inv_id>/edit", methods=["GET", "POST"])
@login_required
@operator_required
def edit(inv_id):
    inv = Inventory.query.get_or_404(inv_id)
    if request.method == "POST":
        inv.name = request.form.get("name", inv.name).strip()
        inv.description = request.form.get("description", "").strip()
        inv.content = request.form.get("content", inv.content)
        db.session.commit()
        flash("Inventory updated.", "success")
        return redirect(url_for("inventories.index"))
    return render_template("inventories/form.html", inventory=inv)


@inventories_bp.route("/<int:inv_id>/delete", methods=["POST"])
@login_required
@operator_required
def delete(inv_id):
    inv = Inventory.query.get_or_404(inv_id)
    if inv.job_templates.count() > 0:
        flash(
            "Cannot delete this inventory because it is used in one or more job templates.",
            "danger",
        )
        return redirect(url_for("inventories.index"))

    db.session.delete(inv)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(
            "Cannot delete this inventory because it is used in one or more job templates.",
            "danger",
        )
        return redirect(url_for("inventories.index"))
    flash(f"Inventory '{inv.name}' deleted.", "success")
    return redirect(url_for("inventories.index"))


@inventories_bp.route("/<int:inv_id>/targets")
@login_required
def targets(inv_id):
    inv = Inventory.query.get_or_404(inv_id)
    groups, hosts = _extract_inventory_targets(inv.content)
    return jsonify({"groups": groups, "hosts": hosts})
