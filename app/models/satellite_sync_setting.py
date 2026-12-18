import json
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app

from app.extensions import db


class SatelliteSyncSetting(db.Model):
    __tablename__ = "satellite_sync_settings"

    id = db.Column(db.Integer, primary_key=True)
    base_url = db.Column(db.String(255), nullable=False, default="")
    username = db.Column(db.String(128), nullable=False, default="")
    encrypted_password = db.Column(db.LargeBinary, nullable=True)
    inventory_name = db.Column(db.String(128), nullable=False, default="Satellite Inventory")
    verify_ssl = db.Column(db.Boolean, nullable=False, default=True)
    include_host_ip = db.Column(db.Boolean, nullable=False, default=False)
    sync_host_facts = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def _fernet(self):
        key = current_app.config["ENCRYPTION_KEY"]
        if not key:
            raise RuntimeError(
                "ENCRYPTION_KEY is not configured. "
                "Set it in your .env file before saving Satellite sync credentials."
            )
        return Fernet(key)

    def set_password(self, password: str):
        payload = {"password": password or ""}
        self.encrypted_password = self._fernet().encrypt(json.dumps(payload).encode())

    def get_password(self) -> str:
        if not self.encrypted_password:
            return ""
        try:
            data = json.loads(self._fernet().decrypt(self.encrypted_password).decode())
            return data.get("password", "")
        except InvalidToken:
            raise RuntimeError(
                "Cannot decrypt saved Satellite sync password. "
                "The ENCRYPTION_KEY appears to have changed. Save the settings again."
            )

