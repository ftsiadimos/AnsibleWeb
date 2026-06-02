from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required
from app.extensions import db
from app.models import Inventory
from app.decorators import operator_required

inventories_bp = Blueprint("inventories", __name__, url_prefix="/inventories")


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
    db.session.delete(inv)
    db.session.commit()
    flash(f"Inventory '{inv.name}' deleted.", "success")
    return redirect(url_for("inventories.index"))
