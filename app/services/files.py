"""Filesystem helpers scoped to a single server's files directory."""

from __future__ import annotations

import shutil
import stat
import zipfile
from datetime import datetime
from pathlib import Path

MAX_EDIT_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20000


class FileError(Exception):
    pass


def _root(root: Path) -> Path:
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def safe_path(root: Path, rel: str) -> Path:
    root = _root(root)
    rel = (rel or "").strip().lstrip("/")
    candidate = (root / rel).resolve()
    if candidate != root and root not in candidate.parents:
        raise FileError("Invalid path.")
    return candidate


def rel_path(root: Path, path: Path) -> str:
    return path.resolve().relative_to(_root(root)).as_posix()


def list_dir(root: Path, rel: str = "") -> dict:
    target = safe_path(root, rel)
    if not target.exists():
        raise FileError("Directory not found.")
    if not target.is_dir():
        raise FileError("Not a directory.")
    entries = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        try:
            st = child.stat()
            entries.append(
                {
                    "name": child.name,
                    "path": rel_path(root, child),
                    "is_dir": child.is_dir(),
                    "size": 0 if child.is_dir() else st.st_size,
                    "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                }
            )
        except OSError:
            continue
    return {"path": rel_path(root, target), "entries": entries}


def read_file(root: Path, rel: str) -> str:
    target = safe_path(root, rel)
    if not target.is_file():
        raise FileError("File not found.")
    if target.stat().st_size > MAX_EDIT_BYTES:
        raise FileError("File is too large to edit here. Download it instead.")
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise FileError("This file is binary and cannot be edited as text.")


def write_file(root: Path, rel: str, content: str) -> None:
    target = safe_path(root, rel)
    if target.is_dir():
        raise FileError("Path is a directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def make_dir(root: Path, rel: str, name: str) -> None:
    parent = safe_path(root, rel)
    name = (name or "").strip()
    if not name or "/" in name or name in (".", ".."):
        raise FileError("Invalid folder name.")
    (parent / name).mkdir(exist_ok=False)


def make_file(root: Path, rel: str, name: str) -> None:
    parent = safe_path(root, rel)
    name = (name or "").strip()
    if not name or "/" in name or name in (".", ".."):
        raise FileError("Invalid file name.")
    target = parent / name
    if target.exists():
        raise FileError("A file with that name already exists.")
    target.write_text("", encoding="utf-8")


def rename(root: Path, rel: str, new_name: str) -> None:
    target = safe_path(root, rel)
    if target == _root(root):
        raise FileError("Cannot rename the root directory.")
    new_name = (new_name or "").strip()
    if not new_name or "/" in new_name or new_name in (".", ".."):
        raise FileError("Invalid name.")
    dest = target.parent / new_name
    if dest.exists():
        raise FileError("An item with that name already exists.")
    target.rename(dest)


def delete(root: Path, rel: str) -> None:
    target = safe_path(root, rel)
    if target == _root(root):
        raise FileError("Cannot delete the root directory.")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()


def save_upload(root: Path, rel: str, filename: str, data: bytes) -> None:
    if len(data) > MAX_UPLOAD_BYTES:
        raise FileError("Upload is larger than 64 MB.")
    parent = safe_path(root, rel)
    name = Path(filename or "").name
    if not name:
        raise FileError("Invalid file name.")
    parent.mkdir(parents=True, exist_ok=True)
    (parent / name).write_bytes(data)


def compress(root: Path, rel: str) -> str:
    target = safe_path(root, rel)
    if target == _root(root):
        raise FileError("Open a folder inside the server before compressing.")
    if not target.exists():
        raise FileError("Path not found.")
    if target.is_file() and target.suffix.lower() == ".zip":
        raise FileError("This is already a ZIP archive.")
    archive = target.with_name(target.name + ".zip")
    if archive.exists():
        raise FileError("A ZIP with that name already exists.")

    total = 0
    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            if target.is_file():
                zf.write(target, target.name)
            else:
                for path in target.rglob("*"):
                    if path.is_symlink():
                        continue
                    if path.is_file():
                        total += path.stat().st_size
                        if total > MAX_ARCHIVE_BYTES:
                            raise FileError("Folder is too large to compress (1 GB limit).")
                        zf.write(path, path.relative_to(target.parent).as_posix())
    except Exception:
        archive.unlink(missing_ok=True)
        raise
    return rel_path(root, archive)


def decompress(root: Path, rel: str) -> str:
    target = safe_path(root, rel)
    if not target.is_file():
        raise FileError("Archive not found.")
    if not zipfile.is_zipfile(target):
        raise FileError("This file is not a ZIP archive.")

    folder = target.parent / (target.stem or "extracted")

    try:
        with zipfile.ZipFile(target) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise FileError("Archive has too many files (20,000 limit).")
            if sum(info.file_size for info in infos) > MAX_ARCHIVE_BYTES:
                raise FileError("Archive is too large to extract (1 GB limit).")

            names = [info.filename for info in infos if info.filename]
            tops = {name.split("/", 1)[0] for name in names}
            strip_prefix = ""
            if len(tops) == 1:
                top = next(iter(tops))
                nested = any("/" in name for name in names)
                if nested and all(name == top or name.startswith(top + "/") for name in names):
                    candidate = target.parent / top
                    if not candidate.exists():
                        folder = candidate
                        strip_prefix = top + "/"

            if folder.exists():
                raise FileError("Destination folder already exists.")
            base = folder.resolve()

            for info in infos:
                if stat.S_ISLNK(info.external_attr >> 16):
                    continue
                name = info.filename
                if strip_prefix and name.startswith(strip_prefix):
                    name = name[len(strip_prefix):]
                if not name:
                    continue
                dest = (folder / name).resolve()
                if dest != base and base not in dest.parents:
                    raise FileError("Archive contains an unsafe path.")
                if info.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, dest.open("wb") as out:
                    shutil.copyfileobj(src, out)
    except FileError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, RuntimeError) as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise FileError("Could not extract this archive.") from exc
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return rel_path(root, folder)
