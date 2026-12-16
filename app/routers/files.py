from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..security import require_user_api
from ..services import files as file_svc
from ..services.servers import get_owned_server, server_files_dir

router = APIRouter(prefix="/servers/{server_id}/files")


def _root(server_id: int, user: User, db: Session):
    server = get_owned_server(db, server_id, user)
    if server is None:
        raise HTTPException(status_code=404, detail="Server not found")
    return server_files_dir(server)


def _guard(fn):
    try:
        return fn()
    except file_svc.FileError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except FileNotFoundError:
        return JSONResponse({"ok": False, "error": "Not found"}, status_code=404)


@router.get("/list")
def list_files(
    server_id: int,
    path: str = "",
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(lambda: file_svc.list_dir(root, path))


@router.get("/read")
def read_file(
    server_id: int,
    path: str,
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(lambda: {"ok": True, "path": path, "content": file_svc.read_file(root, path)})


@router.post("/write")
def write_file(
    server_id: int,
    payload: dict = Body(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    path = str(payload.get("path", ""))
    content = str(payload.get("content", ""))

    def _do():
        file_svc.write_file(root, path, content)
        return {"ok": True}

    return _guard(_do)


@router.post("/mkdir")
def mkdir(
    server_id: int,
    payload: dict = Body(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(
        lambda: (
            file_svc.make_dir(root, str(payload.get("path", "")), str(payload.get("name", ""))),
            {"ok": True},
        )[1]
    )


@router.post("/newfile")
def newfile(
    server_id: int,
    payload: dict = Body(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(
        lambda: (
            file_svc.make_file(root, str(payload.get("path", "")), str(payload.get("name", ""))),
            {"ok": True},
        )[1]
    )


@router.post("/rename")
def rename(
    server_id: int,
    payload: dict = Body(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(
        lambda: (
            file_svc.rename(root, str(payload.get("path", "")), str(payload.get("new_name", ""))),
            {"ok": True},
        )[1]
    )


@router.post("/delete")
def delete(
    server_id: int,
    payload: dict = Body(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(
        lambda: (file_svc.delete(root, str(payload.get("path", ""))), {"ok": True})[1]
    )


@router.post("/compress")
def compress(
    server_id: int,
    payload: dict = Body(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(
        lambda: {"ok": True, "path": file_svc.compress(root, str(payload.get("path", "")))}
    )


@router.post("/decompress")
def decompress(
    server_id: int,
    payload: dict = Body(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    return _guard(
        lambda: {"ok": True, "path": file_svc.decompress(root, str(payload.get("path", "")))}
    )


@router.post("/upload")
async def upload(
    server_id: int,
    path: str = "",
    file: UploadFile = File(...),
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    data = await file.read()
    return _guard(
        lambda: (file_svc.save_upload(root, path, file.filename or "upload.bin", data), {"ok": True})[1]
    )


@router.get("/download")
def download(
    server_id: int,
    path: str,
    user: User = Depends(require_user_api),
    db: Session = Depends(get_db),
):
    root = _root(server_id, user, db)
    try:
        target = file_svc.safe_path(root, path)
    except file_svc.FileError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return FileResponse(target, filename=target.name, media_type=media)
