"""Process lifecycle controller for Kadvora Agent Hub (`pm start`, `pm stop`, `pm restart`, `pm server`)."""

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .config import get_config_dir, get_data_dir, get_repo_root, parse_dotenv_file

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4310


def get_pid_file(port: int = DEFAULT_PORT) -> Path:
    suffix = "" if port == DEFAULT_PORT else f"-{port}"
    return get_data_dir(create=False) / f"hub{suffix}.pid"


def get_log_file(port: int = DEFAULT_PORT) -> Path:
    suffix = "" if port == DEFAULT_PORT else f"-{port}"
    return get_data_dir(create=False) / f"hub{suffix}.log"


def _load_dotenv_file(env_path: Path) -> dict[str, str]:
    """Parse a .env file safely without executing arbitrary shell expansions."""
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
            if not match:
                continue
            key, val = match.group(1), match.group(2).strip()
            if (len(val) >= 2) and (
                (val.startswith('"') and val.endswith('"'))
                or (val.startswith("'") and val.endswith("'"))
            ):
                val = val[1:-1]
            loaded[key] = val
    except OSError:
        pass
    return loaded


def _pid_exists(pid: int) -> bool:
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pid_is_stopped(pid: int) -> bool:
    stat_file = Path(f"/proc/{pid}/stat")
    if not stat_file.exists():
        return False
    try:
        parts = stat_file.read_text(encoding="utf-8").split()
        # Field 3 (index 2) is process state: 'T' or 't' means stopped (Ctrl+Z)
        return len(parts) > 2 and parts[2] in {"T", "t"}
    except OSError:
        return False


def _find_uvicorn_pids(port: int = DEFAULT_PORT) -> list[int]:
    """Find running kadvora_pm uvicorn processes bound to `port` via PID file + pgrep."""
    pids: set[int] = set()
    pid_file = get_pid_file(port)
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            if _pid_exists(pid):
                pids.add(pid)
        except (ValueError, OSError):
            pass

    if shutil.which("pgrep"):
        try:
            proc = subprocess.run(
                ["pgrep", "-f", f"uvicorn kadvora_pm\\.api:app.*--port {port}"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            for ln in proc.stdout.splitlines():
                ln = ln.strip()
                if ln.isdigit():
                    pid = int(ln)
                    if pid != os.getpid() and _pid_exists(pid):
                        pids.add(pid)
        except (subprocess.SubprocessError, OSError):
            pass

    return sorted(pids)


def _health_check(host: str, port: int, timeout: float = 0.8) -> bool:
    url = f"http://{host}:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def build_frontend() -> None:
    """Compile the React/Vite frontend into backend/src/kadvora_pm/static/."""
    repo = get_repo_root()
    frontend_dir = repo / "frontend"
    if not (frontend_dir / "package.json").exists():
        raise FileNotFoundError(f"No se encontró frontend/package.json en {frontend_dir}")

    env = os.environ.copy()
    fnm_bin = Path.home() / ".local" / "share" / "fnm" / "aliases" / "default" / "bin"
    if fnm_bin.exists():
        env["PATH"] = f"{fnm_bin}:{env.get('PATH', '')}"

    npm_bin = shutil.which("npm", path=env.get("PATH"))
    if not npm_bin:
        raise RuntimeError("No se encontró `npm` en PATH (ni en fnm).")

    proc = subprocess.run(
        [npm_bin, "run", "build"],
        cwd=str(frontend_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Error compilando frontend:\n{proc.stderr or proc.stdout}")


def stop_server(port: int = DEFAULT_PORT) -> dict[str, Any]:
    """Stop any running Kadvora Agent Hub server on `port` cleanly (including Ctrl+Z suspended ones)."""
    pids = _find_uvicorn_pids(port)
    pid_file = get_pid_file(port)

    if not pids:
        pid_file.unlink(missing_ok=True)
        return {"stopped": False, "pids": [], "port": port, "message": f"No había servidor activo en el puerto {port}."}

    for pid in pids:
        try:
            os.kill(pid, signal.SIGCONT)
        except OSError:
            pass
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        alive = [p for p in pids if _pid_exists(p)]
        if not alive:
            break
        time.sleep(0.15)

    still_alive = [p for p in pids if _pid_exists(p)]
    for pid in still_alive:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    if still_alive:
        time.sleep(0.2)

    pid_file.unlink(missing_ok=True)
    return {
        "stopped": True,
        "pids": pids,
        "port": port,
        "message": f"Servidor detenido en puerto {port} (PID {', '.join(map(str, pids))}).",
    }


def strip_pm_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a copy of `env` (or `os.environ`) with all `PM_*` orchestration variables removed.

    Prevents a worker-triggered `pm restart` or `pm ui` from leaking `PM_PARENT_RUN_ID` /
    `PM_ROOT_RUN_ID` into the detached Hub daemon and attaching unrelated UI runs to that tree.
    """
    source = os.environ if env is None else env
    return {k: v for k, v in source.items() if not k.startswith("PM_")}


def start_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    build: bool = False,
    reload: bool = False,
) -> dict[str, Any]:
    """Start Kadvora Agent Hub detached in the background (idempotent: restarts cleanly if already running)."""
    repo = get_repo_root()
    static_index = repo / "backend" / "src" / "kadvora_pm" / "static" / "index.html"
    if build or not static_index.exists():
        build_frontend()

    # Stop any existing instance on this port first
    stop_server(port)

    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    pid_file = get_pid_file(port)
    log_file = get_log_file(port)

    env = strip_pm_env()
    for env_path in (get_config_dir(create=False) / ".env", repo / ".env"):
        for k, v in parse_dotenv_file(env_path).items():
            if k.startswith("PM_"):
                continue
            if v:
                env.setdefault(k, v)

    uvicorn_bin = repo / ".venv" / "bin" / "uvicorn"
    if uvicorn_bin.exists():
        cmd = [str(uvicorn_bin)]
    else:
        cmd = [sys.executable, "-m", "uvicorn"]

    cmd.extend(
        [
            "kadvora_pm.api:app",
            "--host",
            host,
            "--port",
            str(port),
            "--timeout-graceful-shutdown",
            "2",
        ]
    )
    if reload:
        cmd.extend(["--reload", "--reload-dir", str(repo / "backend" / "src")])

    with log_file.open("a", encoding="utf-8") as log_handle:
        log_handle.write(f"\n--- [kadvora-pm] Starting on http://{host}:{port} ---\n")
        log_handle.flush()
        proc = subprocess.Popen(
            cmd,
            cwd=str(repo),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=log_handle,
            start_new_session=True,
        )

    pid_file.write_text(str(proc.pid), encoding="utf-8")

    # Wait up to 6s for /api/health to respond
    deadline = time.monotonic() + 6.0
    healthy = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        if _health_check(host, port):
            healthy = True
            break
        time.sleep(0.2)

    if not healthy and proc.poll() is not None:
        pid_file.unlink(missing_ok=True)
        tail = read_server_logs(port=port, lines=20)
        raise RuntimeError(f"El servidor se cerró al arrancar (código {proc.returncode}).\n{tail}")

    return {
        "running": True,
        "healthy": healthy,
        "pid": proc.pid,
        "url": f"http://{host}:{port}",
        "log_path": str(log_file),
    }


def ensure_server_running(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
) -> dict[str, Any]:
    """Ensure a healthy local Hub daemon is listening on `host:port` without racing concurrent callers."""
    if _health_check(host, port):
        return {
            "running": True,
            "healthy": True,
            "started_now": False,
            "url": f"http://{host}:{port}",
        }

    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    lock_path = data_dir / f"hub-{port}.start.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            # Double-check after acquiring lock in case a parallel dispatch already booted the daemon
            if _health_check(host, port):
                return {
                    "running": True,
                    "healthy": True,
                    "started_now": False,
                    "url": f"http://{host}:{port}",
                }
            res = start_server(host=host, port=port, build=False, reload=False)
            if not res.get("healthy"):
                raise RuntimeError(
                    f"El Hub daemon arrancó en http://{host}:{port} pero /api/health no respondió a tiempo."
                )
            res["started_now"] = True
            return res
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def server_status(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> dict[str, Any]:
    """Return running, health, PID, and log path status for the local hub server."""
    pids = _find_uvicorn_pids(port)
    healthy = _health_check(host, port)
    stopped_pids = [p for p in pids if _pid_is_stopped(p)]
    return {
        "running": bool(pids) or healthy,
        "healthy": healthy,
        "suspended": bool(stopped_pids),
        "pids": pids,
        "url": f"http://{host}:{port}",
        "log_path": str(get_log_file(port)),
    }


def read_server_logs(port: int = DEFAULT_PORT, lines: int = 50) -> str:
    log_file = get_log_file(port)
    if not log_file.exists():
        return "(Sin logs todavía)"
    try:
        all_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(all_lines[-max(1, lines) :])
    except OSError as exc:
        return f"(No se pudo leer {log_file}: {exc})"
