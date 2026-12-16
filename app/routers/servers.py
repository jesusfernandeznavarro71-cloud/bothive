from __future__ import annotations

import asyncio
import re
import secrets
import shutil
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, Form, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..config import RUNTIMES, SERVERS_DIR
from ..database import SessionLocal, get_db
from ..models import Activity, Backup, Database, EnvVar, Server, User, utcnow
from ..plans import PLANS, get_plan
from ..process_manager import dir_size, manager
from ..security import get_current_user, read_session_token, require_user, require_user_api
from ..services import backups as backup_svc
from ..services.servers import (
    build_spec,
    clean_packages,
    default_startup,
    get_owned_server,
    read_dotenv,
    seed_files,
    server_env,
    server_files_dir,
)
from ..web import render

router = APIRouter()


def _server_or_404(server_id: int, user: User, db: Session) -> Server:
    server = get_owned_server(db, server_id, user)
    if server is None:
        raise HTTPException(status_code=404, detail="Server not found")
    return server


def _ctx(server: Server, db: Session) -> dict:
    plan = get_plan(server.plan)
    mp = manager.get(server.id)
    env_vars = (
        db.query(EnvVar).filter(EnvVar.server_id == server.id).order_by(EnvVar.key).all()
    )
    expired = bool(server.expires_at and server.expires_at < utcnow())
    return {
        "server": server,
        "plan": plan,
        "live_status": mp.status,
        "stats": dict(mp.stats),
        "uptime": mp.uptime,
        "disk_used": dir_size(server_files_dir(server)),
        "env_vars": env_vars,
        "env_count": len(env_vars) + len(read_dotenv(server_files_dir(server))),
        "expired": expired,
        "plan_list": list(PLANS.values()),
        "runtimes": RUNTIMES,
    }


def _log(db: Session, server: Server, user: User, action: str, detail: str) -> None:
    db.add(Activity(server_id=server.id, user_id=user.id, action=action, detail=detail))


# --------------------------------------------------------------------- pages
@router.get("/servers/{server_id}")
def overview(
    server_id: int,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    return RedirectResponse(f"/servers/{server.id}/app", status_code=302)


@router.get("/servers/{server_id}/app")
def app_page(
    server_id: int,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    ctx = _ctx(server, db)
    activity = (
        db.query(Activity)
        .filter(Activity.server_id == server.id)
        .order_by(Activity.created_at.desc())
        .limit(10)
        .all()
    )
    backups = (
        db.query(Backup).filter(Backup.server_id == server.id).order_by(Backup.created_at.desc()).all()
    )
    databases = (
        db.query(Database).filter(Database.server_id == server.id).order_by(Database.created_at).all()
    )
    try:
        files = sorted(
            p.name + ("/" if p.is_dir() else "")
            for p in server_files_dir(server).iterdir()
            if not p.name.startswith(".")
        )[:300]
    except OSError:
        files = []
    return render(
        request,
        "server_app.html",
        user,
        active="dashboard",
        active_tab="app",
        activity=activity,
        backup_count=len(backups),
        db_count=len(databases),
        backups=backups,
        databases=databases,
        files=files,
        initial_path="",
        ok=request.query_params.get("ok"),
        error=request.query_params.get("err"),
        **ctx,
    )


@router.get("/servers/{server_id}/console")
def console_page(
    server_id: int,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    return render(
        request,
        "server_console.html",
        user,
        active="dashboard",
        active_tab="console",
        **_ctx(server, db),
    )


@router.get("/servers/{server_id}/files")
def files_page(
    server_id: int,
    request: Request,
    path: str = "",
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    return render(
        request,
        "server_files.html",
        user,
        active="dashboard",
        active_tab="files",
        initial_path=path,
        **_ctx(server, db),
    )


@router.get("/servers/{server_id}/backups")
def backups_page(
    server_id: int,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    backups = (
        db.query(Backup).filter(Backup.server_id == server.id).order_by(Backup.created_at.desc()).all()
    )
    return render(
        request,
        "server_backups.html",
        user,
        active="dashboard",
        active_tab="backups",
        backups=backups,
        ok=request.query_params.get("ok"),
        error=request.query_params.get("err"),
        **_ctx(server, db),
    )


@router.get("/servers/{server_id}/databases")
def databases_page(
    server_id: int,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    databases = (
        db.query(Database).filter(Database.server_id == server.id).order_by(Database.created_at).all()
    )
    return render(
        request,
        "server_databases.html",
        user,
        active="dashboard",
        active_tab="databases",
        databases=databases,
        ok=request.query_params.get("ok"),
        error=request.query_params.get("err"),
        **_ctx(server, db),
    )


@router.get("/servers/{server_id}/startup")
def startup_page(
    server_id: int,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    root = server_files_dir(server)
    try:
        files = sorted(
            p.name + ("/" if p.is_dir() else "")
            for p in root.iterdir()
            if not p.name.startswith(".")
        )[:300]
    except OSError:
        files = []
    return render(
        request,
        "server_startup.html",
        user,
        active="dashboard",
        active_tab="startup",
        files=files,
        ok=request.query_params.get("ok"),
        error=request.query_params.get("err"),
        **_ctx(server, db),
    )


@router.post("/servers/{server_id}/startup")
def update_startup(
    server_id: int,
    runtime: str = Form(...),
    version: str = Form(...),
    main_file: str = Form(...),
    extra_packages: str = Form(""),
    startup_command: str = Form(""),
    auto_restart: str = Form("off"),
    restart: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    base = f"/servers/{server.id}/startup"

    if runtime not in RUNTIMES:
        return RedirectResponse(f"{base}?err=Unknown+runtime", status_code=303)
    if version not in RUNTIMES[runtime]["versions"]:
        version = RUNTIMES[runtime]["versions"][0]

    main_file = main_file.strip()
    if not main_file or "/" in main_file or ".." in main_file or len(main_file) > 255:
        return RedirectResponse(
            f"{base}?err=Entry+file+must+be+a+file+name+in+the+server+root", status_code=303
        )

    packages, bad = clean_packages(extra_packages)
    if bad is not None:
        return RedirectResponse(f"{base}?err=Invalid+package+name", status_code=303)

    server.runtime = runtime
    server.runtime_version = version
    server.main_file = main_file
    server.extra_packages = packages
    server.startup_command = (
        startup_command.strip()[:512] or default_startup(runtime, main_file, version)
    )
    server.auto_restart = auto_restart == "on"
    _log(db, server, user, "startup", f"Runtime {RUNTIMES[runtime]['label']} {version} \u2022 {main_file}")
    db.commit()

    if restart:
        expired = bool(server.expires_at and server.expires_at < utcnow())
        if server.suspended or expired:
            return RedirectResponse(f"{base}?err=Server+cannot+start", status_code=303)
        mp = manager.get(server.id)
        if mp.is_active:
            manager.stop(server.id)
        env_vars = db.query(EnvVar).filter(EnvVar.server_id == server.id).all()
        ok, _ = manager.start(build_spec(server, env_vars))
        if not ok:
            return RedirectResponse(f"{base}?err=Saved+but+the+server+failed+to+start", status_code=303)
        return RedirectResponse(f"{base}?ok=Startup+saved+and+server+restarting", status_code=303)

    return RedirectResponse(f"{base}?ok=Startup+settings+saved", status_code=303)


@router.get("/servers/{server_id}/settings")
def settings_page(
    server_id: int,
    request: Request,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    return render(
        request,
        "server_settings.html",
        user,
        active="dashboard",
        active_tab="settings",
        ok=request.query_params.get("ok"),
        error=request.query_params.get("err"),
        **_ctx(server, db),
    )


# ------------------------------------------------------------------- actions
@router.get("/servers/{server_id}/stats")
def stats(
    server_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    mp = manager.get(server.id)
    return {
        "status": mp.status,
        "cpu": mp.stats.get("cpu", 0),
        "mem_mb": mp.stats.get("mem_mb", 0),
        "mem_limit_mb": server.memory_limit_mb,
        "cpu_limit": server.cpu_limit,
        "uptime": mp.uptime,
        "disk_used": dir_size(server_files_dir(server)),
        "disk_limit_mb": server.disk_limit_mb,
        "exit_code": mp.exit_code,
    }


@router.get("/servers/{server_id}/metrics")
def metrics(
    server_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    return {
        "status": manager.get(server.id).status,
        "cpu_limit": server.cpu_limit,
        "mem_limit_mb": server.memory_limit_mb,
        "history": manager.history(server.id),
    }


@router.post("/servers/{server_id}/power/{action}")
def power(
    server_id: int,
    action: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    mp = manager.get(server.id)
    expired = bool(server.expires_at and server.expires_at < utcnow())

    if action in ("start", "restart"):
        if server.suspended:
            return JSONResponse({"ok": False, "message": "Server is suspended."}, status_code=403)
        if expired:
            return JSONResponse(
                {"ok": False, "message": "Server expired. Renew it before starting."}, status_code=403
            )
        if not server_files_dir(server).exists() or not any(server_files_dir(server).iterdir()):
            return JSONResponse(
                {"ok": False, "message": "No files found. Upload your bot or reinstall the server."},
                status_code=400,
            )
        env_vars = db.query(EnvVar).filter(EnvVar.server_id == server.id).all()
        if action == "restart" and mp.is_active:
            manager.stop(server.id)
        ok, msg = manager.start(build_spec(server, env_vars))
    elif action == "stop":
        ok, msg = manager.stop(server.id)
    elif action == "kill":
        ok, msg = manager.kill(server.id)
    else:
        raise HTTPException(status_code=400, detail="Unknown action")

    _log(db, server, user, "power", f"{action}: {msg}")
    db.commit()
    return {"ok": ok, "message": msg, "status": manager.get(server.id).status}


@router.post("/servers/{server_id}/renew")
def renew(
    server_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    plan = get_plan(server.plan)
    now = utcnow()
    if user.is_admin:
        server.expires_at = None
        server.last_renewed_at = now
        _log(db, server, user, "renew", "Owner server: never expires")
        db.commit()
        return RedirectResponse(f"/servers/{server.id}?ok=Owner+server+never+expires", status_code=303)
    base = server.expires_at if server.expires_at and server.expires_at > now else now
    server.expires_at = base + timedelta(days=plan["renewal_days"])
    server.last_renewed_at = now
    _log(db, server, user, "renew", f"Renewed until {server.expires_at:%Y-%m-%d}")
    db.commit()
    return RedirectResponse(
        f"/servers/{server.id}?ok=Renewed+until+{server.expires_at:%Y-%m-%d}", status_code=303
    )


@router.post("/servers/{server_id}/settings")
def update_settings(
    server_id: int,
    name: str = Form(...),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    name = name.strip()
    if 2 <= len(name) <= 64:
        server.name = name
    _log(db, server, user, "settings", "Updated server name")
    db.commit()
    return RedirectResponse("/servers/%d/settings?ok=Settings+saved" % server.id, status_code=303)


@router.post("/servers/{server_id}/upgrade")
def upgrade(
    server_id: int,
    plan: str = Form(...),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    if plan not in PLANS:
        return RedirectResponse(f"/servers/{server.id}/settings?err=Invalid+plan", status_code=303)
    new_plan = PLANS[plan]
    old_plan = get_plan(server.plan)
    if plan == server.plan:
        return RedirectResponse(f"/servers/{server.id}/settings?err=Already+on+this+plan", status_code=303)

    unlimited = bool(user.is_admin)
    db_count = db.query(Database).filter(Database.server_id == server.id).count()
    backup_count = db.query(Backup).filter(Backup.server_id == server.id).count()
    if not unlimited and (db_count > new_plan["databases"] or backup_count > new_plan["backups"]):
        return RedirectResponse(
            f"/servers/{server.id}/settings?err=Remove+extra+databases+or+backups+before+downgrading",
            status_code=303,
        )

    cost = 0 if unlimited else max(0, new_plan["price_credits"] - old_plan["price_credits"])
    if not unlimited and user.credits < cost:
        return RedirectResponse(f"/servers/{server.id}/settings?err=Not+enough+credits", status_code=303)

    if not unlimited:
        user.credits -= cost
    server.plan = plan
    if unlimited:
        server.memory_limit_mb = 65536
        server.disk_limit_mb = 1048576
        server.cpu_limit = 10000
        server.expires_at = None
    else:
        server.memory_limit_mb = new_plan["ram_mb"]
        server.disk_limit_mb = new_plan["disk_mb"]
        server.cpu_limit = new_plan["cpu"]
        if new_plan["renewal_days"] >= 30:
            server.expires_at = utcnow() + timedelta(days=new_plan["renewal_days"])
    _log(db, server, user, "plan", f"Changed plan to {new_plan['name']} (cost {cost} credits)")
    db.commit()
    return RedirectResponse(
        f"/servers/{server.id}/settings?ok=Plan+updated+to+{new_plan['name']}", status_code=303
    )


@router.post("/servers/{server_id}/install")
def install_deps(
    server_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    mp = manager.get(server.id)
    if mp.is_active:
        return JSONResponse({"ok": False, "message": "Stop the server before installing."}, status_code=400)
    runtime = RUNTIMES[server.runtime]
    root = server_files_dir(server)
    extra = (server.extra_packages or "").strip()
    has_manifest = (root / ("requirements.txt" if server.runtime == "python" else "package.json")).exists()
    if not has_manifest and not extra:
        name = "requirements.txt" if server.runtime == "python" else "package.json"
        return JSONResponse(
            {"ok": False, "message": f"No {name} found to install."}, status_code=400
        )

    if has_manifest:
        install_command = runtime["install_command"] + (f" {extra}" if extra else "")
    else:
        prefix = "pip install --no-cache-dir" if server.runtime == "python" else "npm install --no-audit --no-fund"
        install_command = f"{prefix} {extra}"

    env_vars = db.query(EnvVar).filter(EnvVar.server_id == server.id).all()
    env = server_env(server, env_vars)
    _log(db, server, user, "install", f"Ran {install_command}")
    db.commit()

    import threading

    threading.Thread(
        target=manager.run_task,
        args=(
            server.id,
            install_command,
            str(root),
            server.runtime,
            server.memory_limit_mb,
            env,
        ),
        daemon=True,
    ).start()
    return {"ok": True, "message": "Installation started \u2014 watch the console."}


@router.post("/servers/{server_id}/reinstall")
def reinstall(
    server_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    manager.stop(server.id)
    root = server_files_dir(server)
    for child in root.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    seed_files(server, user)
    _log(db, server, user, "reinstall", "Reinstalled server files")
    db.commit()
    return RedirectResponse(f"/servers/{server.id}/files?ok=Server+reinstalled", status_code=303)


@router.post("/servers/{server_id}/delete")
def delete_server(
    server_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    manager.stop(server.id)
    base = SERVERS_DIR / str(server.id)
    shutil.rmtree(base, ignore_errors=True)
    db.query(EnvVar).filter(EnvVar.server_id == server.id).delete()
    db.query(Backup).filter(Backup.server_id == server.id).delete()
    db.query(Database).filter(Database.server_id == server.id).delete()
    db.query(Activity).filter(Activity.server_id == server.id).delete()
    db.delete(server)
    db.commit()
    return RedirectResponse("/dashboard?ok=Server+deleted", status_code=303)


# ------------------------------------------------------------------- backups
def _safe_backup(server: Server, backup_id: int, db: Session) -> Backup:
    backup = db.get(Backup, backup_id)
    if not backup or backup.server_id != server.id:
        raise HTTPException(status_code=404, detail="Backup not found")
    return backup


@router.post("/servers/{server_id}/backups/create")
def create_backup(
    server_id: int,
    name: str = Form(""),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    plan = get_plan(server.plan)
    count = db.query(Backup).filter(Backup.server_id == server.id).count()
    if plan["backups"] == 0:
        return RedirectResponse(
            f"/servers/{server.id}/backups?err=Backups+are+not+available+on+the+Free+plan",
            status_code=303,
        )
    if count >= plan["backups"]:
        return RedirectResponse(
            f"/servers/{server.id}/backups?err=Backup+limit+reached+({plan['backups']})",
            status_code=303,
        )
    label = name.strip() or f"Backup {datetime.utcnow():%Y-%m-%d %H:%M}"
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    filename = f"backup-{server.id}-{stamp}.zip"
    path = backup_svc.create_archive(server.id, filename)
    db.add(
        Backup(
            server_id=server.id,
            name=label[:120],
            filename=filename,
            size_bytes=path.stat().st_size,
        )
    )
    _log(db, server, user, "backup", f"Created backup {label}")
    db.commit()
    return RedirectResponse(f"/servers/{server.id}/backups?ok=Backup+created", status_code=303)


@router.get("/servers/{server_id}/backups/{backup_id}/download")
def download_backup(
    server_id: int,
    backup_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    backup = _safe_backup(server, backup_id, db)
    path = backup_svc.backup_dir(server.id) / backup.filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Backup archive missing")
    return FileResponse(path, filename=backup.filename, media_type="application/zip")


@router.post("/servers/{server_id}/backups/{backup_id}/restore")
def restore_backup(
    server_id: int,
    backup_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    backup = _safe_backup(server, backup_id, db)
    manager.stop(server.id)
    backup_svc.restore_archive(server.id, backup.filename)
    _log(db, server, user, "backup", f"Restored backup {backup.name}")
    db.commit()
    return RedirectResponse(f"/servers/{server.id}/backups?ok=Backup+restored", status_code=303)


@router.post("/servers/{server_id}/backups/{backup_id}/delete")
def delete_backup(
    server_id: int,
    backup_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    backup = _safe_backup(server, backup_id, db)
    backup_svc.remove_archive(server.id, backup.filename)
    db.delete(backup)
    _log(db, server, user, "backup", "Deleted a backup")
    db.commit()
    return RedirectResponse(f"/servers/{server.id}/backups?ok=Backup+deleted", status_code=303)


# ----------------------------------------------------------------- databases
@router.post("/servers/{server_id}/databases/create")
def create_database(
    server_id: int,
    name: str = Form(...),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    plan = get_plan(server.plan)
    count = db.query(Database).filter(Database.server_id == server.id).count()
    if plan["databases"] == 0:
        return RedirectResponse(
            f"/servers/{server.id}/databases?err=Databases+are+not+available+on+the+Free+plan",
            status_code=303,
        )
    if count >= plan["databases"]:
        return RedirectResponse(
            f"/servers/{server.id}/databases?err=Database+limit+reached+({plan['databases']})",
            status_code=303,
        )
    slug = re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_")[:32]
    if not slug:
        return RedirectResponse(
            f"/servers/{server.id}/databases?err=Invalid+database+name", status_code=303
        )
    if db.query(Database).filter(Database.server_id == server.id, Database.name == slug).first():
        return RedirectResponse(
            f"/servers/{server.id}/databases?err=Database+already+exists", status_code=303
        )
    data_dir = server_files_dir(server) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / f"{slug}.db").touch()
    db.add(
        Database(
            server_id=server.id,
            name=slug,
            engine="sqlite",
            username=f"bh_{slug}",
            password=secrets.token_urlsafe(12),
        )
    )
    _log(db, server, user, "database", f"Created database {slug}")
    db.commit()
    return RedirectResponse(f"/servers/{server.id}/databases?ok=Database+created", status_code=303)


@router.post("/servers/{server_id}/databases/{database_id}/delete")
def delete_database(
    server_id: int,
    database_id: int,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    record = db.get(Database, database_id)
    if record and record.server_id == server.id:
        (server_files_dir(server) / "data" / f"{record.name}.db").unlink(missing_ok=True)
        db.delete(record)
        _log(db, server, user, "database", f"Deleted database {record.name}")
        db.commit()
    return RedirectResponse(f"/servers/{server.id}/databases?ok=Database+deleted", status_code=303)


# ---------------------------------------------------------- HTTP console fallback
@router.get("/servers/{server_id}/console/logs")
def console_logs(
    server_id: int,
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    mp = manager.get(server.id)
    with mp.lock:
        lines = list(mp.log_lines)
        total = mp.log_total
        status = mp.status
        uptime = mp.uptime
        stats = dict(mp.stats)
    return {
        "lines": lines,
        "total": total,
        "status": status,
        "uptime": uptime,
        "cpu": stats.get("cpu", 0),
        "mem_mb": stats.get("mem_mb", 0),
        "mem_limit_mb": server.memory_limit_mb,
    }


@router.post("/servers/{server_id}/console/command")
def console_command(
    server_id: int,
    command: str = Body(..., embed=True),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    server = _server_or_404(server_id, user, db)
    ok, message = manager.send_command(server.id, str(command))
    return JSONResponse({"ok": ok, "message": message})


# ---------------------------------------------------------------- websockets
def _ws_user(websocket: WebSocket) -> tuple[User | None, Session]:
    db = SessionLocal()
    token = websocket.cookies.get("bh_session")
    uid = read_session_token(token) if token else None
    user = db.get(User, uid) if uid else None
    return user, db


@router.websocket("/ws/servers/{server_id}/console")
async def console_ws(websocket: WebSocket, server_id: int):
    user, db = _ws_user(websocket)
    server = None
    if user:
        server = get_owned_server(db, server_id, user)
    if not user or not server:
        await websocket.close(code=4401)
        db.close()
        return

    await websocket.accept()
    mp = manager.get(server_id)
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    manager.subscribe(mp, queue, loop)

    async def status_payload() -> dict:
        return {
            "type": "status",
            "status": mp.status,
            "uptime": mp.uptime,
            "cpu": mp.stats.get("cpu", 0),
            "mem_mb": mp.stats.get("mem_mb", 0),
            "mem_limit_mb": server.memory_limit_mb,
        }

    async def sender() -> None:
        while True:
            try:
                line = await asyncio.wait_for(queue.get(), timeout=4)
            except asyncio.TimeoutError:
                await websocket.send_json(await status_payload())
            else:
                await websocket.send_json({"type": "log", "line": line})

    async def receiver() -> None:
        while True:
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "command":
                cmd = str(msg.get("command", ""))
                if cmd:
                    manager.send_command(server_id, cmd)
            elif msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})

    try:
        await websocket.send_json(await status_payload())
        await asyncio.gather(sender(), receiver())
    except (WebSocketDisconnect, RuntimeError, Exception):
        pass
    finally:
        manager.unsubscribe(mp, queue)
        db.close()
