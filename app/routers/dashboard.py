from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import RUNTIMES
from ..database import get_db
from ..models import Activity, Announcement, Server, User, utcnow
from ..plans import PLANS, get_plan, plan_list
from ..process_manager import manager
from ..security import (
    generate_identifier,
    hash_password,
    require_user,
    verify_password,
)
from ..services.servers import default_startup, server_view, seed_files
from ..web import public_base_url, render

router = APIRouter()


@router.get("/")
def landing(request: Request, db: Session = Depends(get_db)):
    from ..security import get_current_user

    user = get_current_user(request, db)
    return render(request, "landing.html", user, active="home")


@router.get("/pricing")
def pricing(request: Request, db: Session = Depends(get_db)):
    from ..security import get_current_user

    user = get_current_user(request, db)
    return render(request, "pricing.html", user, active="pricing")


@router.get("/docs")
def docs(request: Request, db: Session = Depends(get_db)):
    from ..security import get_current_user

    user = get_current_user(request, db)
    return render(request, "docs.html", user, active="docs")


@router.get("/s/{identifier}")
def public_status(identifier: str, request: Request, db: Session = Depends(get_db)):
    server = (
        db.query(Server)
        .filter(func.lower(Server.identifier) == identifier.strip().lower())
        .first()
    )
    if not server:
        raise HTTPException(status_code=404)
    mp = manager.get(server.id)
    return render(
        request,
        "public_status.html",
        None,
        server=server,
        plan=get_plan(server.plan),
        status=mp.status,
        uptime=mp.uptime,
        history=manager.history(server.id)[-30:],
    )


@router.get("/faq")
def faq(request: Request, db: Session = Depends(get_db)):
    from ..security import get_current_user

    user = get_current_user(request, db)
    return render(request, "faq.html", user, active="faq")


@router.get("/dashboard")
def dashboard(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    servers = (
        db.query(Server).filter(Server.user_id == user.id).order_by(Server.created_at.desc()).all()
    )
    views = [server_view(s) for s in servers]
    running = sum(1 for v in views if v["live_status"] == "running")
    activity = (
        db.query(Activity)
        .filter(Activity.user_id == user.id)
        .order_by(Activity.created_at.desc())
        .limit(8)
        .all()
    )
    total_disk = sum(v["disk_used"] for v in views)
    total_ram = sum(v["stats"].get("mem_mb", 0) for v in views)
    announcements = (
        db.query(Announcement)
        .filter(Announcement.active.is_(True))
        .order_by(Announcement.created_at.desc())
        .limit(5)
        .all()
    )
    return render(
        request,
        "dashboard.html",
        user,
        active="dashboard",
        views=views,
        running=running,
        activity=activity,
        total_disk=total_disk,
        total_ram=total_ram,
        announcements=announcements,
        referral_link=f"{public_base_url(request)}/register?ref={user.referral_code}",
    )


@router.get("/account")
def account(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    server_count = db.query(Server).filter(Server.user_id == user.id).count()
    referral_count = db.query(User).filter(User.referred_by == user.id).count()
    return render(
        request,
        "account.html",
        user,
        active="account",
        server_count=server_count,
        referral_count=referral_count,
        referral_link=f"{public_base_url(request)}/register?ref={user.referral_code}",
        ok=request.query_params.get("ok"),
        error=request.query_params.get("err"),
    )


@router.post("/account/password")
def change_password(
    request: Request,
    current: str = Form(""),
    new: str = Form(...),
    confirm: str = Form(...),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    if user.password_hash and not verify_password(current, user.password_hash):
        return RedirectResponse("/account?err=Current+password+is+incorrect", status_code=303)
    if len(new) < 8:
        return RedirectResponse("/account?err=New+password+must+be+at+least+8+characters", status_code=303)
    if new != confirm:
        return RedirectResponse("/account?err=Passwords+do+not+match", status_code=303)
    user.password_hash = hash_password(new)
    db.add(Activity(user_id=user.id, action="account", detail="Password changed"))
    db.commit()
    return RedirectResponse("/account?ok=Password+updated", status_code=303)


@router.get("/servers/new")
def new_server_page(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    servers = db.query(Server).filter(Server.user_id == user.id).all()
    return render(
        request,
        "create_server.html",
        user,
        active="dashboard",
        plan_list=plan_list(),
        runtimes=RUNTIMES,
        current_plan=servers[0].plan if servers else "free",
        server_count=len(servers),
        error=request.query_params.get("err"),
    )


def _allowed_servers(servers: list[Server]) -> int:
    if not servers:
        return PLANS["free"]["max_servers"]
    return max(PLANS.get(s.plan, PLANS["free"])["max_servers"] for s in servers)


@router.post("/servers")
def create_server(
    request: Request,
    name: str = Form(...),
    runtime: str = Form(...),
    version: str = Form(...),
    plan: str = Form("free"),
    main_file: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    servers = db.query(Server).filter(Server.user_id == user.id).all()
    unlimited = bool(user.is_admin)
    if not unlimited and len(servers) >= _allowed_servers(servers):
        return RedirectResponse("/servers/new?err=Server+limit+reached+for+your+plan", status_code=303)

    name = name.strip()
    if len(name) < 2 or len(name) > 64:
        return RedirectResponse("/servers/new?err=Name+must+be+2-64+characters", status_code=303)
    if runtime not in RUNTIMES:
        return RedirectResponse("/servers/new?err=Invalid+runtime", status_code=303)
    if version not in RUNTIMES[runtime]["versions"]:
        version = RUNTIMES[runtime]["versions"][0]
    plan_key = plan if plan in PLANS else "free"
    chosen = get_plan(plan_key)

    if chosen["price_credits"] > 0 and not unlimited:
        if user.credits < chosen["price_credits"]:
            return RedirectResponse("/servers/new?err=Not+enough+credits+for+that+plan", status_code=303)
        user.credits -= chosen["price_credits"]

    taken = {s.identifier for s in db.query(Server).all()}
    identifier = generate_identifier(name, taken)
    main_file = main_file.strip() or RUNTIMES[runtime]["default_file"]
    if "/" in main_file:
        main_file = RUNTIMES[runtime]["default_file"]

    memory_limit_mb = chosen["ram_mb"]
    disk_limit_mb = chosen["disk_mb"]
    cpu_limit = chosen["cpu"]
    expires_at = utcnow() + timedelta(days=chosen["renewal_days"])
    if unlimited:
        memory_limit_mb, disk_limit_mb, cpu_limit = 65536, 1048576, 10000
        expires_at = None

    server = Server(
        user_id=user.id,
        name=name,
        identifier=identifier,
        runtime=runtime,
        runtime_version=version,
        plan=plan_key,
        main_file=main_file,
        startup_command=default_startup(runtime, main_file, version),
        memory_limit_mb=memory_limit_mb,
        disk_limit_mb=disk_limit_mb,
        cpu_limit=cpu_limit,
        status="stopped",
        expires_at=expires_at,
    )
    db.add(server)
    db.flush()
    db.add(Activity(server_id=server.id, user_id=user.id, action="server", detail="Server created"))
    db.commit()

    seed_files(server, user)
    manager.get(server.id)
    return RedirectResponse(f"/servers/{server.id}", status_code=303)
