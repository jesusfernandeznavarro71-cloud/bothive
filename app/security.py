import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from .config import ADMIN_EMAILS, SECRET_KEY, SESSION_COOKIE, SESSION_MAX_AGE
from .database import get_db
from .models import User, utcnow

_serializer = URLSafeTimedSerializer(SECRET_KEY, salt="bothive-session")
_PBKDF2_ROUNDS = 240_000

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, rounds, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        expected = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds))
        return hmac.compare_digest(expected.hex(), digest)
    except (ValueError, TypeError):
        return False


def create_session_token(user_id: int) -> str:
    return _serializer.dumps({"uid": user_id})


def read_session_token(token: str) -> Optional[int]:
    try:
        data = _serializer.loads(token, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict):
        return None
    uid = data.get("uid")
    return uid if isinstance(uid, int) else None


def set_session_cookie(response, user_id: int) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(user_id),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    uid = read_session_token(token)
    if uid is None:
        return None
    return db.get(User, uid)


def require_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    user = get_current_user(request, db)
    if user is None:
        raise HTTPException(
            status_code=303,
            headers={"Location": f"/login?next={request.url.path}"},
        )
    return user


def require_user_api(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    user = get_current_user(request, db)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def require_admin(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    user = require_user(request, db)
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def validate_signup(email: str, username: str, password: str) -> list[str]:
    errors = []
    if not EMAIL_RE.match(email or ""):
        errors.append("Enter a valid email address.")
    if not USERNAME_RE.match(username or ""):
        errors.append("Username must be 3-32 characters (letters, numbers, _ . -).")
    if len(password or "") < 8:
        errors.append("Password must be at least 8 characters.")
    return errors


def is_admin_email(email: str | None) -> bool:
    return bool(email) and email.strip().lower() in ADMIN_EMAILS


def new_referral_code() -> str:
    return secrets.token_hex(4).upper()


def generate_identifier(name: str, taken) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "server").lower()).strip("-") or "server"
    base = base[:20]
    candidate = base
    i = 1
    while candidate in taken:
        i += 1
        candidate = f"{base}-{i}"
    return candidate


def free_expiry() -> datetime:
    return utcnow() + timedelta(days=4)
