from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from app.extensions import db
from app.models import User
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
