from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from ..config import SERVERS_DIR


def backup_dir(server_id: int) -> Path:
    path = SERVERS_DIR / str(server_id) / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def files_dir(server_id: int) -> Path:
    path = SERVERS_DIR / str(server_id) / "files"
    path.mkdir(parents=True, exist_ok=True)
    return path


def create_archive(server_id: int, filename: str) -> Path:
    """Zip the server's files directory into its backups folder."""
    source = files_dir(server_id)
    dest = backup_dir(server_id) / filename
    tmp = dest.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(source).as_posix())
    tmp.replace(dest)
    return dest


def restore_archive(server_id: int, filename: str) -> None:
    archive = backup_dir(server_id) / filename
    if not archive.exists():
        raise FileNotFoundError("Backup archive not found.")
    target = files_dir(server_id)
    for child in target.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            # Guard against zip-slip.
            dest = (target / member.filename).resolve()
            if target.resolve() not in dest.parents and dest != target.resolve():
                continue
            zf.extract(member, target)


def remove_archive(server_id: int, filename: str) -> None:
    archive = backup_dir(server_id) / filename
    if archive.exists():
        archive.unlink()
