"""Telling whether a process is still the one that was recorded."""
import os
import subprocess
from pathlib import Path
from typing import Optional


PROC = Path("/proc")
HAVE_PROC = (PROC / "self" / "stat").exists()


def _proc_stat(pid: int) -> Optional[list]:
    """The fields of ``/proc/<pid>/stat`` after the command name, which may itself hold spaces and
    parentheses. None when there is no such process."""
    try:
        text = (PROC / str(pid) / "stat").read_text()
    except OSError:
        return None
    return text[text.rindex(")") + 2:].split()


def _proc_start(pid: int) -> Optional[str]:
    fields = _proc_stat(pid)
    return f"proc:{fields[19]}" if fields and len(fields) > 19 else None


def _ps(pid: int, field: str) -> Optional[str]:
    # ps prints times in the reader's time zone, and a start has to read the same to every process.
    try:
        out = subprocess.run(["ps", "-o", f"{field}=", "-p", str(pid)], capture_output=True, text=True,
                             env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _ps_start(pid: int) -> Optional[str]:
    return _ps(pid, "lstart")


def _state(pid: int) -> Optional[str]:
    """The process's state letter, read from ``/proc`` where it exists and from ``ps`` elsewhere. "X" is
    dead. None when it can't be read."""
    if HAVE_PROC:
        fields = _proc_stat(pid)
        return fields[0] if fields else "X"
    return (_ps(pid, "stat") or "")[:1] or None


def start_time(pid: int) -> Optional[str]:
    """When a process started, read from ``/proc`` where it exists (tagged ``proc:``) and from ``ps``
    elsewhere (docs/decisions/0021). None when there is no such process or it can't be read."""
    return _proc_start(pid) if HAVE_PROC else _ps_start(pid)


def _start_like(pid: int, recorded: str) -> Optional[str]:
    """The start of ``pid``, read the same way ``recorded`` was, so the two can be compared."""
    return _proc_start(pid) if recorded.startswith("proc:") else _ps_start(pid)


def exists(pid: int) -> bool:
    """Whether a process with this id is alive. One that has exited but not been reaped is not."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return _state(pid) not in ("Z", "X")


def is_same_process(pid: int, started: Optional[str]) -> bool:
    """True while ``pid`` is the process that was recorded with start time ``started``. A process
    that exists but whose start can't be read counts as the same one: the callers would rather wait
    for a dead process than start beside a live one."""
    if not exists(pid):
        return False
    if not started:
        return True
    now = _start_like(pid, started)
    return now is None or now == started
