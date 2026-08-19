import json
from datetime import datetime
from flask import current_app
from cryptography.fernet import Fernet, InvalidToken
from app.extensions import db


CREDENTIAL_TYPES = {
    "ssh_key": "SSH Private Key",
    "username_password": "Username / Password",
    "vault_password": "Vault Password",
}


class Credential(db.Model):
    __tablename__ = "credentials"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.Text, default="")
    cred_type = db.Column(db.String(30), nullable=False)  # ssh_key/username_password/vault_password
    # Fernet-encrypted JSON blob
    encrypted_data = db.Column(db.LargeBinary, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    job_templates = db.relationship("JobTemplate", backref="credential", lazy="dynamic")

    # ------------------------------------------------------------------
    # Encryption helpers
    # ------------------------------------------------------------------
    def _fernet(self):
        key = current_app.config["ENCRYPTION_KEY"]
        if not key:
            raise RuntimeError(
                "ENCRYPTION_KEY is not configured. "
                "Set it in your .env file before storing credentials."
            )
        return Fernet(key)

    def set_data(self, payload: dict):
        """Encrypt and store a dict of credential fields."""
        f = self._fernet()
        self.encrypted_data = f.encrypt(json.dumps(payload).encode())

    def get_data(self) -> dict:
        """Decrypt and return the credential fields dict."""
        f = self._fernet()
        try:
            return json.loads(f.decrypt(self.encrypted_data).decode())
        except InvalidToken:
            raise RuntimeError(
                f"Cannot decrypt credential '{self.name}': the ENCRYPTION_KEY "
                "has changed since this credential was saved. Re-save the credential "
                "to re-encrypt it with the current key."
            )

    @property
    def type_label(self):
        return CREDENTIAL_TYPES.get(self.cred_type, self.cred_type)

    def __repr__(self):
        return f"<Credential {self.name} ({self.cred_type})>"
