from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from app.extensions import db
import secrets


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="viewer")  # admin/operator/viewer
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    api_token = db.Column(db.String(64), unique=True, index=True, nullable=True)
    theme_preference = db.Column(db.String(10), nullable=False, default="dark")

    # Relationships
    jobs = db.relationship("Job", backref="launched_by_user", lazy="dynamic")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def generate_api_token(self):
        self.api_token = secrets.token_hex(32)
        return self.api_token

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_operator(self):
        return self.role in ("admin", "operator")

    def __repr__(self):
        return f"<User {self.username}>"
