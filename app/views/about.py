from pathlib import Path

from flask import Blueprint, render_template
from flask_login import login_required

about_bp = Blueprint("about", __name__, url_prefix="/about")


@about_bp.route("/")
@login_required
def index():
    version_file = Path(__file__).resolve().parents[2] / "VERSION"
    try:
        version = version_file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        version = "Unavailable"
    if not version:
        version = "Unavailable"
    return render_template("about/index.html", version=version)

