from __future__ import annotations

from datetime import datetime

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .config import (
    APP_NAME,
    APP_TAGLINE,
    BASE_DIR,
    DISCORD_ENABLED,
    FREE_DOMAIN,
    RUNTIMES,
)
from .models import Announcement, User, utcnow
from .plans import get_plan, plan_list

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


def filesize(num: int | None) -> str:
    num = num or 0
    step = 1024.0
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < step:
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= step
    return f"{num:.1f} PB"


def fmt_dt(dt: datetime | None) -> str:
    if not dt:
        return "\u2014"
    return dt.strftime("%b %d, %Y %H:%M")


def timeago(dt: datetime | None) -> str:
    if not dt:
        return "\u2014"
    delta = (utcnow() - dt).total_seconds()
    future = delta < 0
    delta = abs(delta)
    if delta < 60:
        text = "just now"
        return text if not future else "in a moment"
    for unit, secs in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if delta >= secs:
            n = int(delta // secs)
            label = f"{n} {unit}{'s' if n != 1 else ''}"
            return f"in {label}" if future else f"{label} ago"
    return "just now"


def duration(seconds: int | None) -> str:
    seconds = int(seconds or 0)
    if seconds <= 0:
        return "0s"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes and not days:
        parts.append(f"{minutes}m")
    if not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


templates.env.filters["filesize"] = filesize
templates.env.filters["dt"] = fmt_dt
templates.env.filters["timeago"] = timeago
templates.env.filters["duration"] = duration


def active_announcements(limit: int = 3):
    from .database import SessionLocal

    db = SessionLocal()
    try:
        return (
            db.query(Announcement)
            .filter(Announcement.active.is_(True))
            .order_by(Announcement.created_at.desc())
            .limit(limit)
            .all()
        )
    finally:
        db.close()


templates.env.globals.update(
    app_name=APP_NAME,
    app_tagline=APP_TAGLINE,
    free_domain=FREE_DOMAIN,
    plans=plan_list(),
    get_plan=get_plan,
    runtimes=RUNTIMES,
    discord_enabled=DISCORD_ENABLED,
    current_year=datetime.utcnow().year,
    active_announcements=active_announcements,
)


def public_base_url(request: Request) -> str:
    """Build the externally visible base URL, honoring reverse-proxy headers."""
    headers = request.headers
    proto = headers.get("x-forwarded-proto", request.url.scheme)
    host = headers.get("x-forwarded-host") or headers.get("host")
    if host:
        return f"{proto}://{host}".rstrip("/")
    return str(request.base_url).rstrip("/")


def render(request: Request, name: str, user: User | None = None, **ctx):
    context = {"request": request, "user": user, **ctx}
    return templates.TemplateResponse(request, name, context)
