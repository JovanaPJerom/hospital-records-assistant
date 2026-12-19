"""Passwords (PBKDF2), JWT login tokens and role checks."""
import datetime as dt
import hashlib
import hmac
import os

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import SessionLocal, User

ITERATIONS = 150_000
bearer = HTTPBearer(auto_error=False)

# what each role may do
PERMISSIONS = {
    "clinical": {"patients_read", "patient_chat", "upload", "review", "documents_read"},
    "receptionist": {"patients_basic", "upload", "review", "documents_read"},
    "hr": set(),
    "admin": {"patients_read", "patient_chat", "upload", "review", "documents_read", "audit", "patients_basic"},
}


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, ITERATIONS)
    return f"pbkdf2${ITERATIONS}${salt.hex()}${h.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, iters, salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def create_token(user: User) -> str:
    exp = dt.datetime.utcnow() + dt.timedelta(hours=settings.token_hours)
    return jwt.encode({"sub": user.username, "role": user.role, "exp": exp}, settings.secret_key, algorithm="HS256")


def get_db():
    with SessionLocal() as s:
        yield s


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if not cred:
        raise HTTPException(401, "Not logged in")
    try:
        data = jwt.decode(cred.credentials, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired, please log in again")
    user = db.get(User, data["sub"])
    if not user or not user.active:
        raise HTTPException(401, "Unknown or disabled user")
    return user


def can(user: User, permission: str) -> bool:
    return permission in PERMISSIONS.get(user.role, set())


def require(permission: str):
    def dep(user: User = Depends(current_user)) -> User:
        if not can(user, permission):
            raise HTTPException(403, f"Your role ({user.role}) is not allowed to do this")
        return user
    return dep
