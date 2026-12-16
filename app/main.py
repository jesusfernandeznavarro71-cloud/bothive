from __future__ import annotations

import re
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import ADMIN_EMAILS, ADMIN_TEMP_PASSWORD, BASE_DIR, SERVERS_DIR
from .database import SessionLocal, init_db
from .models import Server, User, utcnow
from .process_manager import manager
from .routers import admin, auth, dashboard, files, servers
from .security import hash_password, new_referral_code
from .services.servers import build_spec, seed_files
from .web import render


def _persist_status(server_id: int, status: str) -> None:
    db: Session = SessionLocal()
    try:
        server = db.get(Server, server_id)
        if server:
            server.status = status
            db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


DEMO_MAIN = """import os
import time

print("BotHive demo bot online")
print(f"Running on Python {os.sys.version.split()[0]}")
tick = 0
while True:
    tick += 1
    print(f"[heartbeat] tick {tick} | pid {os.getpid()}")
    time.sleep(3)
"""


def seed_demo() -> None:
    db: Session = SessionLocal()
    try:
        if db.query(User).count() > 0:
            return
        admin_user = User(
            email="admin@bothive.dev",
            username="admin",
            password_hash=hash_password("admin1234"),
            credits=5000,
            referral_code="ADMIN000",
            is_admin=True,
        )
        demo_user = User(
            email="demo@bothive.dev",
            username="demo",
            password_hash=hash_password("demo1234"),
            credits=200,
            referral_code="DEMO0001",
        )
        db.add_all([admin_user, demo_user])
        db.commit()

        demo_server = Server(
            user_id=demo_user.id,
            name="Demo Bot",
            identifier="demo-bot",
            runtime="python",
            runtime_version="3.12",
            plan="free",
            main_file="main.py",
            startup_command="python3 main.py",
            memory_limit_mb=308,
            disk_limit_mb=716,
            cpu_limit=25,
            expires_at=utcnow() + timedelta(days=4),
        )
        db.add(demo_server)
        db.commit()
        seed_files(demo_server, demo_user)
        (SERVERS_DIR / str(demo_server.id) / "files" / "main.py").write_text(DEMO_MAIN, encoding="utf-8")
        (SERVERS_DIR / str(demo_server.id) / "files" / "requirements.txt").write_text("", encoding="utf-8")
        manager.get(demo_server.id)
    finally:
        db.close()


def ensure_admins() -> None:
    """Guarantee every allowlisted email has an admin account."""
    db: Session = SessionLocal()
    try:
        for email in ADMIN_EMAILS:
            user = db.query(User).filter(func.lower(User.email) == email).first()
            if user:
                if not user.is_admin:
                    user.is_admin = True
                    db.commit()
                continue
            base = re.sub(r"[^a-z0-9]+", "", email.split("@")[0].lower())[:20] or "admin"
            username = base
            suffix = 1
            while db.query(User).filter(func.lower(User.username) == username).first():
                suffix += 1
                username = f"{base}{suffix}"
            code = new_referral_code()
            while db.query(User).filter_by(referral_code=code).first():
                code = new_referral_code()
            db.add(
                User(
                    email=email,
                    username=username,
                    password_hash=hash_password(ADMIN_TEMP_PASSWORD),
                    credits=5000,
                    referral_code=code,
                    is_admin=True,
                )
            )
            db.commit()
    finally:
        db.close()


def autostart_demo() -> None:
    db: Session = SessionLocal()
    try:
        demo = db.query(Server).filter(Server.identifier == "demo-bot").first()
        if not demo:
            return
        mp = manager.get(demo.id)
        if not mp.is_active:
            env_vars = []
            manager.start(build_spec(demo, env_vars))
    finally:
        db.close()


def autostart_servers() -> None:
    """Bring auto-restart servers back after a panel restart or reboot."""
    db: Session = SessionLocal()
    try:
        now = utcnow()
        servers = (
            db.query(Server)
            .filter(Server.auto_restart.is_(True), Server.suspended.is_(False))
            .all()
        )
        for server in servers:
            if server.expires_at and server.expires_at < now:
                continue
            if not server.startup_command:
                continue
            mp = manager.get(server.id)
            if mp.is_active:
                continue
            try:
                manager.start(build_spec(server, []))
            except Exception:
                continue
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    manager.set_status_callback(_persist_status)
    # Child processes do not survive a panel restart; reset stale state.
    db: Session = SessionLocal()
    try:
        for server in db.query(Server).filter(Server.status != "stopped").all():
            server.status = "stopped"
        db.commit()
    finally:
        db.close()
    seed_demo()
    ensure_admins()
    autostart_demo()
    autostart_servers()
    yield
    manager.shutdown_all()


app = FastAPI(title="BotHive", lifespan=lifespan, docs_url="/api/docs")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(servers.router)
app.include_router(files.router)
app.include_router(admin.router)


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "bothive"}


@app.exception_handler(404)
def not_found(request: Request, exc):
    if request.url.path.startswith(("/api", "/servers", "/ws")):
        return HTMLResponse('{"detail":"Not found"}', status_code=404, media_type="application/json")
    from .security import get_current_user

    db: Session = SessionLocal()
    try:
        user = get_current_user(request, db)
    finally:
        db.close()
    response = render(request, "404.html", user, active="")
    response.status_code = 404
    return response
