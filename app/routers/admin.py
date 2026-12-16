from __future__ import annotations

import os
import platform
import shutil
import time
from datetime import timedelta

import psutil
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import DATA_DIR, DB_PATH, SERVERS_DIR
from ..database import get_db
from ..models import Activity, Announcement, Backup, Database, EnvVar, Server, User, utcnow
from ..plans import get_plan
from ..process_manager import dir_size, manager
from ..security import require_admin
from ..services.servers import build_spec
from ..web import render

router = APIRouter()
_PANEL_START = time.time()


@router.get("/admin")
def admin_panel(
    request: Request,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at).all()
    servers = db.query(Server).order_by(Server.created_at.desc()).all()
    user_map = {u.id: u for u in users}

    server_rows = []
    for s in servers:
        mp = manager.get(s.id)
        server_rows.append(
            {
                "server": s,
                "owner": user_map.get(s.user_id),
                "status": mp.status,
                "cpu": mp.stats.get("cpu", 0),
                "mem_mb": mp.stats.get("mem_mb", 0),
                "uptime": mp.uptime,
                "disk_mb": round(dir_size(SERVERS_DIR / str(s.id) / "files") / 1048576, 1),
            }
        )

    user_rows = []
    for u in users:
        count = db.query(Server).filter(Server.user_id == u.id).count()
        referrals = db.query(User).filter(User.referred_by == u.id).count()
        user_rows.append({"user": u, "servers": count, "referrals": referrals})

    vm = psutil.virtual_memory()
    disk = shutil.disk_usage(str(DATA_DIR))
    node = {
        "cpu": psutil.cpu_percent(interval=0.15),
        "cores": psutil.cpu_count(),
        "mem_used": vm.used // 1048576,
        "mem_total": vm.total // 1048576,
        "mem_pct": vm.percent,
        "disk_used": disk.used // 1048576,
        "disk_total": disk.total // 1048576,
        "disk_pct": round(disk.used / disk.total * 100, 1) if disk.total else 0,
    }
    week_ago = utcnow() - timedelta(days=7)
    totals = {
        "users": len(users),
        "servers": len(servers),
        "running": sum(1 for r in server_rows if r["status"] == "running"),
        "suspended": sum(1 for s in servers if s.suspended),
        "new_week": sum(1 for u in users if u.created_at and u.created_at >= week_ago),
        "credits": db.query(func.coalesce(func.sum(User.credits), 0)).scalar(),
    }

    recent = db.query(Activity).order_by(Activity.created_at.desc()).limit(15).all()
    activity_rows = [{"activity": a, "user": user_map.get(a.user_id)} for a in recent]
    announcements = db.query(Announcement).order_by(Announcement.created_at.desc()).all()

    db_size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    system = {
        "python": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "pid": os.getpid(),
        "processes": len(psutil.Process().children(recursive=True)),
        "db_mb": round(db_size / 1048576, 2),
        "uptime": int(time.time() - _PANEL_START),
    }

    return render(
        request,
        "admin.html",
        user,
        active="admin",
        user_rows=user_rows,
        server_rows=server_rows,
        node=node,
        totals=totals,
        activity_rows=activity_rows,
        announcements=announcements,
        system=system,
        ok=request.query_params.get("ok"),
        error=request.query_params.get("err"),
    )


@router.post("/admin/announcements")
def create_announcement(
    title: str = Form(...),
    body: str = Form(...),
    level: str = Form("info"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    title = title.strip()
    body = body.strip()
    if not title or not body:
        return RedirectResponse("/admin?err=Title+and+message+are+required#announcements", status_code=303)
    if len(title) > 160:
        title = title[:160]
    if len(body) > 5000:
        body = body[:5000]
    if level not in {"info", "success", "warning", "danger"}:
        level = "info"
    db.add(Announcement(title=title, body=body, level=level, created_by=admin.id))
    db.add(Activity(user_id=admin.id, action="announcement", detail=f"Published announcement: {title}"))
    db.commit()
    return RedirectResponse("/admin?ok=Announcement+published#announcements", status_code=303)


@router.post("/admin/announcements/{announcement_id}/toggle")
def toggle_announcement(
    announcement_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    announcement = db.get(Announcement, announcement_id)
    if announcement:
        announcement.active = not announcement.active
        state = "published" if announcement.active else "hidden"
        db.add(Activity(user_id=admin.id, action="announcement", detail=f"{state.capitalize()} announcement: {announcement.title}"))
        db.commit()
    return RedirectResponse("/admin?ok=Announcement+updated#announcements", status_code=303)


@router.post("/admin/announcements/{announcement_id}/delete")
def delete_announcement(
    announcement_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    announcement = db.get(Announcement, announcement_id)
    if announcement:
        db.add(Activity(user_id=admin.id, action="announcement", detail=f"Deleted announcement: {announcement.title}"))
        db.delete(announcement)
        db.commit()
    return RedirectResponse("/admin?ok=Announcement+deleted#announcements", status_code=303)


@router.post("/admin/users/{user_id}/credits")
def adjust_credits(
    user_id: int,
    amount: int = Form(...),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target:
        amount = max(-1_000_000, min(1_000_000, amount))
        target.credits = max(0, min(1_000_000_000, target.credits + amount))
        db.add(Activity(user_id=target.id, action="admin", detail=f"{amount:+d} credits by {admin.username}"))
        db.commit()
    return RedirectResponse("/admin?ok=Credits+updated", status_code=303)


@router.post("/admin/users/{user_id}/toggle-admin")
def toggle_admin(
    user_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if target and target.id != admin.id:
        target.is_admin = not target.is_admin
        db.commit()
    return RedirectResponse("/admin?ok=User+updated", status_code=303)


@router.post("/admin/servers/{server_id}/suspend")
def toggle_suspend(
    server_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    server = db.get(Server, server_id)
    if server:
        server.suspended = not server.suspended
        if server.suspended:
            manager.stop(server.id)
        db.commit()
    return RedirectResponse("/admin?ok=Server+updated", status_code=303)


@router.post("/admin/servers/{server_id}/power/{action}")
def admin_power(
    server_id: int,
    action: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    server = db.get(Server, server_id)
    if not server:
        return RedirectResponse("/admin?err=Server+not+found", status_code=303)
    if action in ("start", "restart"):
        env_vars = db.query(EnvVar).filter(EnvVar.server_id == server.id).all()
        if action == "restart" and manager.get(server.id).is_active:
            manager.stop(server.id)
        manager.start(build_spec(server, env_vars))
    elif action in ("stop", "kill"):
        manager.stop(server.id)
    db.add(Activity(user_id=admin.id, server_id=server.id, action="admin", detail=f"{action} by {admin.username}"))
    db.commit()
    return RedirectResponse("/admin?ok=Server+updated", status_code=303)


@router.post("/admin/servers/{server_id}/delete")
def admin_delete_server(
    server_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    server = db.get(Server, server_id)
    if server:
        manager.stop(server.id)
        shutil.rmtree(SERVERS_DIR / str(server.id), ignore_errors=True)
        db.query(EnvVar).filter(EnvVar.server_id == server.id).delete()
        db.query(Backup).filter(Backup.server_id == server.id).delete()
        db.query(Database).filter(Database.server_id == server.id).delete()
        db.query(Activity).filter(Activity.server_id == server.id).delete()
        db.delete(server)
        db.commit()
    return RedirectResponse("/admin?ok=Server+deleted", status_code=303)
