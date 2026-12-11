import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import OrderedDict

from cryptography.fernet import Fernet
from fastapi import HTTPException


class Security:
    def __init__(self, folder):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / "vault.key"
        if not path.exists():
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
                file.write(Fernet.generate_key())
                file.flush()
                os.fsync(file.fileno())
        self.cipher = Fernet(path.read_bytes())
        self.sessions = OrderedDict()
        self.errors = OrderedDict()

    def encrypt(self, value):
        return self.cipher.encrypt(value.encode()).decode() if value else ""

    def decrypt(self, value):
        return self.cipher.decrypt(value.encode()).decode() if value else ""

    @staticmethod
    def digest(password, salt=None):
        salt = salt or secrets.token_bytes(16)
        return base64.b64encode(
            salt + hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
        ).decode()

    def verify(self, password, saved):
        salt = base64.b64decode(saved)[:16]
        return hmac.compare_digest(self.digest(password, salt), saved)

    def session(self):
        token = secrets.token_urlsafe(32)
        self.sessions[token] = time.monotonic() + 43200
        if len(self.sessions) > 64:
            self.sessions.popitem(last=False)
        return token

    def require(self, request):
        if self.sessions.get(request.cookies.get("console_sid"), 0) <= time.monotonic():
            raise HTTPException(401, "请登录管理后台")
