"""Runtime supervisor for hosted bot processes.

Each hosted server runs as an isolated child process in its own directory.
This module owns the lifecycle: spawn, stream logs, collect resource stats,
enforce a soft memory ceiling, and auto-restart on crash.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import psutil

from .config import SERVERS_DIR

LOG_TAIL = 800


@dataclass
class RuntimeSpec:
    server_id: int
    runtime: str
    command: str
    cwd: str
    env: dict[str, str]
    memory_limit_mb: int
    auto_restart: bool


@dataclass
class ManagedProcess:
    server_id: int
    files_dir: Path
    log_path: Path
    proc: Optional[subprocess.Popen] = None
    status: str = "stopped"
    started_at: Optional[float] = None
    exit_code: Optional[int] = None
    generation: int = 0
    spec: Optional[RuntimeSpec] = None
    stop_requested: bool = False
    oom_killed: bool = False
    restart_count: int = 0
    log_lines: deque = field(default_factory=lambda: deque(maxlen=LOG_TAIL))
    log_total: int = 0
    subscribers: set = field(default_factory=set)
    loop: object = None
    stats: dict = field(default_factory=lambda: {"cpu": 0.0, "mem_mb": 0.0, "mem_limit_mb": 0})
    history: deque = field(default_factory=lambda: deque(maxlen=90))
    lock: threading.RLock = field(default_factory=threading.RLock)

    @property
    def uptime(self) -> int:
        if self.status == "running" and self.started_at:
            return int(time.time() - self.started_at)
        return 0

    @property
    def is_active(self) -> bool:
        return self.proc is not None and self.proc.poll() is None


class ProcessManager:
    def __init__(self) -> None:
        self._processes: dict[int, ManagedProcess] = {}
        self._global_lock = threading.RLock()
        self.status_cb: Optional[Callable[[int, str], None]] = None

    # ------------------------------------------------------------------ setup
    def set_status_callback(self, cb: Callable[[int, str], None]) -> None:
        self.status_cb = cb

    def _notify(self, mp: ManagedProcess, status: str) -> None:
        mp.status = status
        if self.status_cb:
            try:
                self.status_cb(mp.server_id, status)
            except Exception:
                pass

    def get(self, server_id: int) -> ManagedProcess:
        with self._global_lock:
            mp = self._processes.get(server_id)
            if mp is None:
                base = SERVERS_DIR / str(server_id)
                files_dir = base / "files"
                files_dir.mkdir(parents=True, exist_ok=True)
                (base / "backups").mkdir(parents=True, exist_ok=True)
                log_path = base / "console.log"
                mp = ManagedProcess(server_id=server_id, files_dir=files_dir, log_path=log_path)
                self._load_tail(mp)
                self._processes[server_id] = mp
            return mp

    def history(self, server_id: int) -> list[dict]:
        return list(self.get(server_id).history)

    @staticmethod
    def _load_tail(mp: ManagedProcess) -> None:
        if not mp.log_path.exists():
            return
        try:
            with mp.log_path.open("r", encoding="utf-8", errors="replace") as fh:
                tail = deque(fh, maxlen=LOG_TAIL)
            mp.log_lines.extend(line.rstrip("\n") for line in tail)
            mp.log_total = len(mp.log_lines)
        except OSError:
            pass

    # ------------------------------------------------------------------- logs
    def _append_log(self, mp: ManagedProcess, text: str) -> None:
        line = text.rstrip("\n")
        with mp.lock:
            mp.log_lines.append(line)
            mp.log_total += 1
            try:
                with mp.log_path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass
            loop = mp.loop
            subs = list(mp.subscribers)
        if loop is not None:
            for q in subs:
                try:
                    loop.call_soon_threadsafe(q.put_nowait, line)
                except Exception:
                    pass

    def subscribe(self, mp: ManagedProcess, queue, loop) -> None:
        with mp.lock:
            mp.loop = loop
            mp.subscribers.add(queue)
            backlog = list(mp.log_lines)
        for line in backlog[-LOG_TAIL:]:
            try:
                queue.put_nowait(line)
            except Exception:
                break

    def unsubscribe(self, mp: ManagedProcess, queue) -> None:
        with mp.lock:
            mp.subscribers.discard(queue)

    # ---------------------------------------------------------------- process
    @staticmethod
    def _build_env(spec: RuntimeSpec) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": spec.cwd,
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
            "TZ": os.environ.get("TZ", "UTC"),
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "TERM": "xterm-256color",
        }
        if spec.runtime == "node":
            heap = max(96, int(spec.memory_limit_mb * 0.72))
            env["NODE_OPTIONS"] = f"--max-old-space-size={heap}"
            env["NODE_ENV"] = "production"
        env.update(spec.env)
        return env

    @staticmethod
    def _preexec(memory_limit_mb: int, runtime: str):
        def _apply() -> None:
            try:
                import resource

                resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            except Exception:
                pass

        return _apply

    def start(self, spec: RuntimeSpec) -> tuple[bool, str]:
        mp = self.get(spec.server_id)
        with mp.lock:
            if mp.is_active:
                return False, "Server is already running."
            mp.spec = spec
            mp.stop_requested = False
            mp.oom_killed = False
            mp.generation += 1
            gen = mp.generation
            env = self._build_env(spec)
            try:
                proc = subprocess.Popen(
                    spec.command,
                    cwd=spec.cwd,
                    env=env,
                    shell=True,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    start_new_session=True,
                    preexec_fn=self._preexec(spec.memory_limit_mb, spec.runtime),
                )
            except Exception as exc:  # pragma: no cover - defensive
                self._notify(mp, "stopped")
                self._append_log(mp, f"[panel] Failed to start: {exc}")
                return False, str(exc)

            mp.proc = proc
            mp.started_at = time.time()
            mp.exit_code = None
            mp.stats = {"cpu": 0.0, "mem_mb": 0.0, "mem_limit_mb": spec.memory_limit_mb}
            mp.history.clear()
            self._notify(mp, "running")
            self._append_log(
                mp,
                f"[panel] Started process {proc.pid} \u2022 runtime={spec.runtime} "
                f"\u2022 memory={spec.memory_limit_mb}MB",
            )
            self._append_log(mp, f"[panel] $ {spec.command}")

        threading.Thread(target=self._reader, args=(mp, proc, gen), daemon=True).start()
        threading.Thread(target=self._waiter, args=(mp, proc, gen), daemon=True).start()
        threading.Thread(target=self._monitor, args=(mp, proc, gen, spec.memory_limit_mb), daemon=True).start()
        return True, "started"

    def _reader(self, mp: ManagedProcess, proc: subprocess.Popen, gen: int) -> None:
        try:
            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, ""):
                if gen != mp.generation:
                    break
                if line:
                    self._append_log(mp, line)
        except Exception:
            pass
        finally:
            try:
                proc.stdout.close()  # type: ignore[union-attr]
            except Exception:
                pass

    def _waiter(self, mp: ManagedProcess, proc: subprocess.Popen, gen: int) -> None:
        code = proc.wait()
        with mp.lock:
            if gen != mp.generation:
                return
            mp.exit_code = code
            was_stop = mp.stop_requested
            oom = mp.oom_killed
            auto = bool(mp.spec and mp.spec.auto_restart)
            self._append_log(mp, f"[panel] Process exited with code {code}")
            if oom:
                self._append_log(mp, "[panel] Process was killed after exceeding its memory limit.")
            if was_stop:
                self._notify(mp, "stopped")
                mp.started_at = None
                return
            self._notify(mp, "stopped")
            mp.started_at = None
            if auto and gen == mp.generation:
                mp.restart_count += 1
                self._notify(mp, "restarting")
                self._append_log(mp, "[panel] Auto-restart enabled \u2014 restarting in 3s\u2026")

        if auto and gen == mp.generation and not was_stop:
            def _restart() -> None:
                time.sleep(3)
                with mp.lock:
                    if gen != mp.generation or mp.stop_requested or mp.is_active:
                        return
                    spec = mp.spec
                if spec is not None:
                    self.start(spec)

            threading.Thread(target=_restart, daemon=True).start()

    def _monitor(self, mp: ManagedProcess, proc: subprocess.Popen, gen: int, limit_mb: int) -> None:
        try:
            base = psutil.Process(proc.pid)
            base.cpu_percent(None)
            for child in base.children(recursive=True):
                try:
                    child.cpu_percent(None)
                except psutil.Error:
                    pass
        except psutil.Error:
            return

        while True:
            time.sleep(2)
            if gen != mp.generation or proc.poll() is not None:
                break
            try:
                tree = [base] + base.children(recursive=True)
                cpu = 0.0
                mem = 0.0
                for p in tree:
                    try:
                        cpu += p.cpu_percent(None)
                        mem += p.memory_info().rss
                    except psutil.Error:
                        continue
                mp.stats = {
                    "cpu": round(cpu, 1),
                    "mem_mb": round(mem / 1048576, 1),
                    "mem_limit_mb": limit_mb,
                }
                mp.history.append(
                    {
                        "t": int(time.time()),
                        "cpu": round(cpu, 1),
                        "mem": round(mem / 1048576, 1),
                    }
                )
                if limit_mb and mem / 1048576 > limit_mb * 1.15:
                    mp.oom_killed = True
                    self._append_log(
                        mp,
                        f"[panel] Memory usage exceeded {limit_mb}MB \u2014 terminating process.",
                    )
                    self._signal_group(proc, signal.SIGTERM)
                    break
            except (psutil.Error, OSError):
                break

    @staticmethod
    def _signal_group(proc: subprocess.Popen, sig: int) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.send_signal(sig)
            except Exception:
                pass

    def stop(self, server_id: int) -> tuple[bool, str]:
        mp = self.get(server_id)
        with mp.lock:
            proc = mp.proc
            if proc is None or proc.poll() is not None:
                self._notify(mp, "stopped")
                mp.started_at = None
                return False, "Server is not running."
            mp.stop_requested = True
            self._notify(mp, "stopping")
        self._append_log(mp, "[panel] Stopping server\u2026")
        self._signal_group(proc, signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._signal_group(proc, signal.SIGKILL)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        with mp.lock:
            mp.started_at = None
            self._notify(mp, "stopped")
        return True, "stopped"

    def restart(self, server_id: int) -> tuple[bool, str]:
        mp = self.get(server_id)
        with mp.lock:
            spec = mp.spec
        self.stop(server_id)
        if spec is None:
            return False, "No previous start configuration."
        time.sleep(0.4)
        return self.start(spec)

    def kill(self, server_id: int) -> tuple[bool, str]:
        mp = self.get(server_id)
        with mp.lock:
            proc = mp.proc
            if proc is None or proc.poll() is not None:
                return False, "Server is not running."
            mp.stop_requested = True
            self._notify(mp, "stopping")
        self._append_log(mp, "[panel] Force killing server\u2026")
        self._signal_group(proc, signal.SIGKILL)
        return True, "killed"

    def send_command(self, server_id: int, command: str) -> tuple[bool, str]:
        mp = self.get(server_id)
        proc = mp.proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False, "Server is not running."
        try:
            proc.stdin.write(command + "\n")
            proc.stdin.flush()
            self._append_log(mp, f"[panel] > {command}")
            return True, "sent"
        except Exception as exc:
            return False, str(exc)

    # ------------------------------------------------------------ one-off task
    def run_task(self, server_id: int, command: str, cwd: str, runtime: str,
                 memory_limit_mb: int, env: dict[str, str]) -> None:
        """Run an install/build command, streaming output to the console."""
        mp = self.get(server_id)
        spec = RuntimeSpec(server_id, runtime, command, cwd, env, memory_limit_mb, False)
        full_env = self._build_env(spec)
        self._notify(mp, "installing")
        self._append_log(mp, f"[panel] Running task: {command}")
        try:
            proc = subprocess.Popen(
                command,
                cwd=cwd,
                env=full_env,
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, ""):
                if line:
                    self._append_log(mp, line)
            code = proc.wait()
            self._append_log(mp, f"[panel] Task finished with code {code}")
        except Exception as exc:
            self._append_log(mp, f"[panel] Task failed: {exc}")
        finally:
            self._notify(mp, "stopped")

    def shutdown_all(self) -> None:
        for server_id in list(self._processes):
            try:
                self.stop(server_id)
            except Exception:
                pass


manager = ProcessManager()


def dir_size(path: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    continue
    except OSError:
        pass
    return total


def count_files(path: Path) -> int:
    n = 0
    try:
        for _root, _dirs, files in os.walk(path):
            n += len(files)
    except OSError:
        pass
    return n
