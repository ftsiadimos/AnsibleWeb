from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required
from app.extensions import db
from app.models import Notification, JobTemplate
from app.models.notification import NOTIFICATION_TYPES
from app.decorators import operator_required

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notifications_bp.route("/<int:tpl_id>")
@login_required
def index(tpl_id):
    tpl = JobTemplate.query.get_or_404(tpl_id)
    notifs = tpl.notifications.all()
    return render_template(
        "notifications/index.html",
        template=tpl,
        notifications=notifs,
        notification_types=NOTIFICATION_TYPES,
    )


@notifications_bp.route("/<int:tpl_id>/new", methods=["GET", "POST"])
@login_required
@operator_required
def create(tpl_id):
    tpl = JobTemplate.query.get_or_404(tpl_id)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        notif_type = request.form.get("notif_type", "")
        on_success = bool(request.form.get("on_success"))
        on_failure = bool(request.form.get("on_failure"))

        if notif_type == "email":
            config = {"recipients": request.form.get("recipients", "")}
        elif notif_type == "webhook":
            config = {"url": request.form.get("webhook_url", "")}
        else:
            flash("Invalid notification type.", "danger")
            return render_template(
                "notifications/form.html",
                template=tpl,
                notification=None,
                notification_types=NOTIFICATION_TYPES,
            )

        notif = Notification(
            name=name,
            job_template_id=tpl.id,
            notif_type=notif_type,
            on_success=on_success,
            on_failure=on_failure,
        )
        notif.config = config
        db.session.add(notif)
        db.session.commit()
        flash(f"Notification '{name}' created.", "success")
        return redirect(url_for("notifications.index", tpl_id=tpl.id))

    return render_template(
        "notifications/form.html",
        template=tpl,
        notification=None,
        notification_types=NOTIFICATION_TYPES,
    )


@notifications_bp.route("/<int:tpl_id>/<int:notif_id>/delete", methods=["POST"])
@login_required
@operator_required
def delete(tpl_id, notif_id):
    notif = Notification.query.get_or_404(notif_id)
    db.session.delete(notif)
    db.session.commit()
    flash("Notification deleted.", "success")
    return redirect(url_for("notifications.index", tpl_id=tpl_id))
