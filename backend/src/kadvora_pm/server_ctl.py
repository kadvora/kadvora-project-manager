"""Process lifecycle controller for Kadvora Project Manager (`pm start`, `pm stop`, `pm restart`, `pm server`)."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .config import (
    HUB_SECRET_ENV_KEYS,
    get_config_dir,
    get_data_dir,
    get_db_path,
    get_repo_root,
    parse_dotenv_file,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4310
SYSTEMD_USER_UNIT = "kadvora-pm.service"


def _has_ephemeral_shell_token() -> bool:
    """Return True when the caller shell exports KADVORA_PM_TOKEN differing from .env files."""
    shell_tok = os.environ.get("KADVORA_PM_TOKEN", "").strip()
    if not shell_tok:
        return False
    file_tok = ""
    for env_path in (get_config_dir(create=False) / ".env", get_repo_root() / ".env"):
        val = (parse_dotenv_file(env_path).get("KADVORA_PM_TOKEN") or "").strip()
        if val:
            file_tok = val
            break
    return shell_tok != file_tok


def _systemd_user_unit_installed(port: int = DEFAULT_PORT) -> bool:
    """Return True when kadvora-pm.service is installed for the default port outside pytest and without a custom shell token."""
    if port != DEFAULT_PORT or os.environ.get("PYTEST_CURRENT_TEST") or _has_ephemeral_shell_token():
        return False
    if not shutil.which("systemctl"):
        return False
    unit_path = Path.home() / ".config" / "systemd" / "user" / SYSTEMD_USER_UNIT
    return unit_path.exists()


def _build_runtime_env() -> dict[str, str]:
    """Build clean daemon environment stripping PM_* and Hub-only catalog secrets while preserving KADVORA_PM_TOKEN parity."""
    repo = get_repo_root()
    env = {k: v for k, v in strip_pm_env().items() if k not in HUB_SECRET_ENV_KEYS}
    extra_bins = [
        Path.home() / ".local" / "share" / "fnm" / "aliases" / "default" / "bin",
        Path.home() / ".local" / "bin",
    ]
    path_parts = [str(p) for p in extra_bins if p.exists()]
    cur_path = env.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    for part in cur_path.split(":"):
        if part and part not in path_parts:
            path_parts.append(part)
    env["PATH"] = ":".join(path_parts)

    for env_path in (get_config_dir(create=False) / ".env", repo / ".env"):
        for k, v in parse_dotenv_file(env_path).items():
            if k.startswith("PM_") or k in HUB_SECRET_ENV_KEYS:
                continue
            if v:
                env.setdefault(k, v)
    return env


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


_FRONTEND_BUILD_ENV_ALLOWLIST: frozenset[str] = frozenset(
    {
        "HOME",
        "PATH",
        "USER",
        "LOGNAME",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "TERM",
        "FNM_DIR",
        "FNM_MULTISHELL_PATH",
        "NODE_OPTIONS",
        "CI",
    }
)


def _is_loopback_host(host: str) -> bool:
    cleaned = (host or "").strip().lower().strip("[]")
    if cleaned == "localhost":
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def _raw_local_get(
    host: str,
    port: int,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 1.0,
) -> tuple[int, dict[str, Any] | list[Any] | None]:
    """Perform a direct loopback HTTP GET with zero proxy use and zero redirect following."""
    if not _is_loopback_host(host):
        return 0, None
    conn_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    conn = http.client.HTTPConnection(conn_host, port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers or {"Accept": "application/json"})
        resp = conn.getresponse()
        status = resp.status
        body = resp.read(65_536)
        if status != 200:
            return status, None
        parsed = json.loads(body.decode("utf-8"))
        return (status, parsed) if isinstance(parsed, (dict, list)) else (status, None)
    except (OSError, http.client.HTTPException, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return 0, None
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _health_check(host: str, port: int, timeout: float = 0.8) -> bool:
    """Verify loopback `/api/health` responds with the exact deterministic `db_id` of our configured `hub.db`."""
    status, data = _raw_local_get(host, port, "/api/health", timeout=timeout)
    if status != 200 or not isinstance(data, dict) or data.get("status") != "ok":
        return False
    remote_db_id = str(data.get("db_id") or "").strip()
    if not remote_db_id:
        return False
    expected_db_id = hashlib.sha256(str(get_db_path().resolve()).encode("utf-8")).hexdigest()[:16]
    return remote_db_id == expected_db_id


def _auth_check(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, timeout: float = 1.5) -> bool:
    """Verify the local Hub daemon's identity first, then confirm it accepts X-Kadvora-Token via O(1) `/api/auth/check`."""
    if not _health_check(host, port, timeout=timeout):
        return False
    from .security import get_or_create_auth_token

    tok = get_or_create_auth_token()
    status, data = _raw_local_get(
        host,
        port,
        "/api/auth/check",
        headers={"X-Kadvora-Token": tok, "Accept": "application/json"},
        timeout=timeout,
    )
    return status == 200 and isinstance(data, dict) and data.get("authenticated") is True


def build_frontend() -> None:
    """Compile the React/Vite frontend into backend/src/kadvora_pm/static/ under a strict env allowlist."""
    repo = get_repo_root()
    frontend_dir = repo / "frontend"
    if not (frontend_dir / "package.json").exists():
        raise FileNotFoundError(f"frontend/package.json not found in {frontend_dir}")

    env = {k: v for k, v in os.environ.items() if k in _FRONTEND_BUILD_ENV_ALLOWLIST}
    env["NODE_ENV"] = "production"
    fnm_bin = Path.home() / ".local" / "share" / "fnm" / "aliases" / "default" / "bin"
    if fnm_bin.exists():
        env["PATH"] = f"{fnm_bin}:{env.get('PATH', '')}"

    npm_bin = shutil.which("npm", path=env.get("PATH"))
    if not npm_bin:
        raise RuntimeError("`npm` was not found in PATH (nor in fnm).")

    proc = subprocess.run(
        [npm_bin, "run", "build"],
        cwd=str(frontend_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Error building frontend:\n{proc.stderr or proc.stdout}")


def stop_server(port: int = DEFAULT_PORT) -> dict[str, Any]:
    """Stop any running Kadvora Project Manager server on `port` cleanly (including systemd --user or Ctrl+Z)."""
    pids_before = _find_uvicorn_pids(port)
    systemd_stopped = False
    if _systemd_user_unit_installed(port):
        try:
            proc_sd = subprocess.run(
                ["systemctl", "--user", "stop", SYSTEMD_USER_UNIT],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            systemd_stopped = proc_sd.returncode == 0 and bool(pids_before)
        except (subprocess.SubprocessError, OSError):
            pass

    pids = _find_uvicorn_pids(port)
    pid_file = get_pid_file(port)

    if not pids:
        pid_file.unlink(missing_ok=True)
        if systemd_stopped:
            return {
                "stopped": True,
                "pids": pids_before,
                "port": port,
                "message": f"Server stopped on port {port} via systemd (PID {', '.join(map(str, pids_before))}).",
            }
        return {"stopped": False, "pids": [], "port": port, "message": f"No active server running on port {port}."}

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
        "message": f"Server stopped on port {port} (PID {', '.join(map(str, pids))}).",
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
    """Start Kadvora Project Manager detached in the background (idempotent: restarts cleanly if already running)."""
    repo = get_repo_root()
    static_index = repo / "backend" / "src" / "kadvora_pm" / "static" / "index.html"
    if build or not static_index.exists():
        build_frontend()

    if _systemd_user_unit_installed(port) and not reload and host == DEFAULT_HOST:
        # Stop any legacy non-systemd uvicorn instance before systemd binds the port
        stop_server(port)
        try:
            proc_ctl = subprocess.run(
                ["systemctl", "--user", "restart", SYSTEMD_USER_UNIT],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            ctl_ok = proc_ctl.returncode == 0
        except (subprocess.SubprocessError, OSError):
            ctl_ok = False
        if ctl_ok:
            deadline_sd = time.monotonic() + 6.0
            healthy_sd = False
            while time.monotonic() < deadline_sd:
                if _health_check(host, port):
                    healthy_sd = True
                    break
                time.sleep(0.2)
            pids_sd = _find_uvicorn_pids(port)
            if healthy_sd and _auth_check(host, port):
                return {
                    "running": True,
                    "healthy": True,
                    "pid": pids_sd[0] if pids_sd else 0,
                    "url": f"http://{host}:{port}",
                    "log_path": str(get_log_file(port)),
                    "managed_by": "systemd",
                }

    # Stop any existing instance on this port first
    stop_server(port)

    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    pid_file = get_pid_file(port)
    log_file = get_log_file(port)

    env = _build_runtime_env()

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

    # Wait up to 6s for /api/health AND authenticated /api/projects parity to respond
    deadline = time.monotonic() + 6.0
    healthy = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        if _auth_check(host, port):
            healthy = True
            break
        time.sleep(0.2)

    if not healthy and proc.poll() is not None:
        pid_file.unlink(missing_ok=True)
        tail = read_server_logs(port=port, lines=20)
        raise RuntimeError(f"Server exited on startup (code {proc.returncode}).\n{tail}")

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
    """Ensure a healthy, token-authenticated local Hub daemon is listening on `host:port` without racing concurrent callers."""
    if _health_check(host, port) and _auth_check(host, port):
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
            if _health_check(host, port) and _auth_check(host, port):
                return {
                    "running": True,
                    "healthy": True,
                    "started_now": False,
                    "url": f"http://{host}:{port}",
                }
            res = start_server(host=host, port=port, build=False, reload=False)
            if not res.get("healthy") or not _auth_check(host, port):
                raise RuntimeError(
                    f"Hub daemon started on http://{host}:{port} but authenticated health check did not succeed."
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
        return "(No logs yet)"
    try:
        all_lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(all_lines[-max(1, lines) :])
    except OSError as exc:
        return f"(Could not read {log_file}: {exc})"


def run_foreground_daemon(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    """Entrypoint for `systemd --user`: loads .env, reconciles orphan runs, logs to hub.log, and execs uvicorn."""
    repo = get_repo_root()
    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    pid_file = get_pid_file(port)
    log_file = get_log_file(port)
    env = _build_runtime_env()

    with contextlib.suppress(Exception):
        from .runner import reconcile_orphan_runs

        reconcile_orphan_runs()

    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    uvicorn_bin = repo / ".venv" / "bin" / "uvicorn"
    cmd = [str(uvicorn_bin)] if uvicorn_bin.exists() else [sys.executable, "-m", "uvicorn"]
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

    os.chdir(str(repo))
    log_fd = os.open(str(log_file), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.write(log_fd, f"\n--- [kadvora-pm systemd] Starting on http://{host}:{port} ---\n".encode())
    os.dup2(log_fd, 1)
    os.dup2(log_fd, 2)
    if log_fd > 2:
        os.close(log_fd)
    os.execvpe(cmd[0], cmd, env)


if __name__ == "__main__":
    run_foreground_daemon()
