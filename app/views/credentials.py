from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required
from sqlalchemy.exc import IntegrityError
from app.extensions import db
from app.models import Credential
from app.models.credential import CREDENTIAL_TYPES
from app.decorators import operator_required

credentials_bp = Blueprint("credentials", __name__, url_prefix="/credentials")


def _build_payload(cred_type, form):
    """Build the credential payload dict from form data (never stored in plaintext)."""
    if cred_type == "ssh_key":
        return {
            "username": form.get("username", ""),
            "private_key": form.get("private_key", ""),
            "passphrase": form.get("passphrase", ""),
        }
    elif cred_type == "username_password":
        return {
            "username": form.get("username", ""),
            "password": form.get("password", ""),
        }
    elif cred_type == "vault_password":
        return {
            "vault_password": form.get("vault_password", ""),
        }
    return {}


@credentials_bp.route("/")
@login_required
def index():
    creds = Credential.query.order_by(Credential.name).all()
    return render_template("credentials/index.html", creds=creds)


@credentials_bp.route("/new", methods=["GET", "POST"])
@login_required
@operator_required
def create():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        cred_type = request.form.get("cred_type", "")
        description = request.form.get("description", "").strip()

        if not name or cred_type not in CREDENTIAL_TYPES:
            flash("Name and a valid credential type are required.", "danger")
            return render_template(
                "credentials/form.html",
                credential=None,
                credential_types=CREDENTIAL_TYPES,
            )

        cred = Credential(name=name, cred_type=cred_type, description=description)
        cred.set_data(_build_payload(cred_type, request.form))
        db.session.add(cred)
        db.session.commit()
        flash(f"Credential '{name}' created.", "success")
        return redirect(url_for("credentials.index"))

    return render_template(
        "credentials/form.html",
        credential=None,
        credential_types=CREDENTIAL_TYPES,
    )


@credentials_bp.route("/<int:cred_id>/edit", methods=["GET", "POST"])
@login_required
@operator_required
def edit(cred_id):
    cred = Credential.query.get_or_404(cred_id)
    if request.method == "POST":
        cred.name = request.form.get("name", cred.name).strip()
        cred.description = request.form.get("description", "").strip()
        # Only re-encrypt if the user submitted new sensitive fields
        new_payload = _build_payload(cred.cred_type, request.form)
        if any(v for v in new_payload.values()):
            cred.set_data(new_payload)
        db.session.commit()
        flash("Credential updated.", "success")
        return redirect(url_for("credentials.index"))
    return render_template(
        "credentials/form.html",
        credential=cred,
        credential_types=CREDENTIAL_TYPES,
    )


@credentials_bp.route("/<int:cred_id>/delete", methods=["POST"])
@login_required
@operator_required
def delete(cred_id):
    cred = Credential.query.get_or_404(cred_id)
    if cred.job_templates.count() > 0:
        flash(
            "Cannot delete this credential because it is used in one or more job templates.",
            "danger",
        )
        return redirect(url_for("credentials.index"))

    db.session.delete(cred)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(
            "Cannot delete this credential because it is used in one or more job templates.",
            "danger",
        )
        return redirect(url_for("credentials.index"))
    flash(f"Credential '{cred.name}' deleted.", "success")
    return redirect(url_for("credentials.index"))
