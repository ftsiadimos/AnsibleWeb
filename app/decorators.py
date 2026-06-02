from functools import wraps
from flask import abort
from flask_login import current_user


def role_required(*roles):
    """Decorator that restricts access to users with one of the given roles."""
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            if current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapped
    return decorator


def operator_required(f):
    return role_required("admin", "operator")(f)


def admin_required(f):
    return role_required("admin")(f)
