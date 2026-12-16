from __future__ import annotations

import secrets
import time
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..config import (
    DISCORD_CLIENT_ID,
    DISCORD_CLIENT_SECRET,
    DISCORD_ENABLED,
    DISCORD_REDIRECT_URI,
    REFERRAL_CREDITS,
    WELCOME_CREDITS,
)
from ..database import get_db
from ..models import Activity, User, utcnow
from ..security import (
    clear_session_cookie,
    get_current_user,
    hash_password,
    is_admin_email,
    new_referral_code,
    set_session_cookie,
    validate_signup,
    verify_password,
)
from ..web import render

router = APIRouter()

# Simple in-process brute-force protection for the login form.
_LOGIN_WINDOW = 600
_LOGIN_MAX = 10
_login_failures: dict[str, list[float]] = {}


def _client_key(request: Request, identifier: str) -> str:
    ip = request.client.host if request.client else "unknown"
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
    return f"{ip}:{identifier.strip().lower()}"


def _rate_limited(key: str) -> bool:
    now = time.time()
    recent = [t for t in _login_failures.get(key, []) if now - t < _LOGIN_WINDOW]
    _login_failures[key] = recent
    return len(recent) >= _LOGIN_MAX


def _record_failure(key: str) -> None:
    _login_failures.setdefault(key, []).append(time.time())


def _clear_failures(key: str) -> None:
    _login_failures.pop(key, None)


def _safe_next(value: str | None) -> str:
    if value and value.startswith("/") and not value.startswith("//"):
        return value
    return "/dashboard"


def _unique_referral(db: Session) -> str:
    while True:
        code = new_referral_code()
        if not db.query(User).filter(User.referral_code == code).first():
            return code


def _unique_username(db: Session, base: str) -> str:
    base = "".join(c for c in base if c.isalnum() or c in "_.-")[:24] or "user"
    candidate = base
    i = 1
    while db.query(User).filter(func.lower(User.username) == candidate.lower()).first():
        i += 1
        candidate = f"{base}{i}"
    return candidate


@router.get("/login")
def login_page(request: Request, next: str = "", db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user:
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "login.html", None, next=next, error=request.query_params.get("err"))


@router.post("/login")
def login_submit(
    request: Request,
    identifier: str = Form(...),
    password: str = Form(...),
    next: str = Form(""),
    db: Session = Depends(get_db),
):
    ident = identifier.strip()
    key = _client_key(request, ident)
    if _rate_limited(key):
        return render(
            request,
            "login.html",
            None,
            next=next,
            error="Too many failed attempts. Please wait a few minutes and try again.",
        )
    user = (
        db.query(User)
        .filter(or_(func.lower(User.email) == ident.lower(), func.lower(User.username) == ident.lower()))
        .first()
    )
    if not user or not verify_password(password, user.password_hash):
        _record_failure(key)
        return render(
            request,
            "login.html",
            None,
            next=next,
            error="Invalid credentials. Check your email/username and password.",
        )
    _clear_failures(key)
    response = RedirectResponse(_safe_next(next), status_code=303)
    set_session_cookie(response, user.id)
    return response


@router.get("/register")
def register_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if user:
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "register.html", None, ref=request.query_params.get("ref", ""), error=None)


@router.post("/register")
def register_submit(
    request: Request,
    email: str = Form(...),
    username: str = Form(...),
    password: str = Form(...),
    referral: str = Form(""),
    db: Session = Depends(get_db),
):
    email = email.strip()
    username = username.strip()
    errors = validate_signup(email, username, password)
    if db.query(User).filter(func.lower(User.email) == email.lower()).first():
        errors.append("An account with that email already exists.")
    if db.query(User).filter(func.lower(User.username) == username.lower()).first():
        errors.append("That username is taken.")
    if errors:
        return render(request, "register.html", None, ref=referral, error=" ".join(errors))

    referrer = None
    if referral.strip():
        referrer = db.query(User).filter(User.referral_code == referral.strip().upper()).first()

    is_first = db.query(User).count() == 0
    user = User(
        email=email,
        username=username,
        password_hash=hash_password(password),
        credits=WELCOME_CREDITS,
        referral_code=_unique_referral(db),
        is_admin=is_first or is_admin_email(email),
        referred_by=referrer.id if referrer else None,
    )
    db.add(user)
    db.flush()
    if referrer:
        referrer.credits += REFERRAL_CREDITS
        db.add(Activity(user_id=referrer.id, action="referral", detail=f"Referral bonus from {username}"))
    db.add(Activity(user_id=user.id, action="account", detail="Account created"))
    db.commit()

    response = RedirectResponse("/dashboard", status_code=303)
    set_session_cookie(response, user.id)
    return response


@router.get("/logout")
def logout():
    response = RedirectResponse("/", status_code=303)
    clear_session_cookie(response)
    return response


@router.get("/auth/discord")
def discord_login(request: Request):
    if not DISCORD_ENABLED:
        return RedirectResponse("/login?err=Discord+login+is+not+configured", status_code=303)
    state = secrets.token_urlsafe(24)
    url = (
        "https://discord.com/oauth2/authorize"
        f"?client_id={quote(DISCORD_CLIENT_ID)}"
        "&response_type=code"
        f"&redirect_uri={quote(DISCORD_REDIRECT_URI, safe='')}"
        "&scope=identify%20email"
        f"&state={state}"
    )
    response = RedirectResponse(url, status_code=303)
    response.set_cookie("bh_oauth_state", state, max_age=600, httponly=True, samesite="lax")
    return response


@router.get("/auth/discord/callback")
async def discord_callback(request: Request, code: str = "", state: str = "", db: Session = Depends(get_db)):
    if not DISCORD_ENABLED:
        return RedirectResponse("/login?err=Discord+login+is+not+configured", status_code=303)
    cookie_state = request.cookies.get("bh_oauth_state")
    if not code or not state or state != cookie_state:
        return RedirectResponse("/login?err=Discord+login+failed", status_code=303)

    async with httpx.AsyncClient(timeout=20) as client:
        token_resp = await client.post(
            "https://discord.com/api/oauth2/token",
            data={
                "client_id": DISCORD_CLIENT_ID,
                "client_secret": DISCORD_CLIENT_SECRET,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": DISCORD_REDIRECT_URI,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if token_resp.status_code != 200:
            return RedirectResponse("/login?err=Discord+token+exchange+failed", status_code=303)
        access_token = token_resp.json().get("access_token")
        me_resp = await client.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if me_resp.status_code != 200:
            return RedirectResponse("/login?err=Discord+profile+fetch+failed", status_code=303)
        me = me_resp.json()

    discord_id = str(me.get("id"))
    email = me.get("email") or f"{discord_id}@discord.local"
    username = me.get("username") or f"user{discord_id}"
    avatar = None
    if me.get("avatar"):
        avatar = f"https://cdn.discordapp.com/avatars/{discord_id}/{me['avatar']}.png"

    user = db.query(User).filter(User.discord_id == discord_id).first()
    if not user:
        user = db.query(User).filter(func.lower(User.email) == email.lower()).first()
    if user:
        user.discord_id = discord_id
        user.discord_username = username
        user.avatar = avatar
    else:
        is_first = db.query(User).count() == 0
        user = User(
            email=email,
            username=_unique_username(db, username),
            password_hash=None,
            credits=WELCOME_CREDITS,
            referral_code=_unique_referral(db),
            is_admin=is_first or is_admin_email(email),
            discord_id=discord_id,
            discord_username=username,
            avatar=avatar,
        )
        db.add(user)
        db.flush()
        db.add(Activity(user_id=user.id, action="account", detail="Account created via Discord"))
    db.commit()

    response = RedirectResponse("/dashboard", status_code=303)
    set_session_cookie(response, user.id)
    response.delete_cookie("bh_oauth_state")
    return response
