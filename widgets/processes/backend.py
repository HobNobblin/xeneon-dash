import threading
import time
from pathlib import Path

import psutil
from fastapi import APIRouter

router = APIRouter()

ATTRS = ["pid", "ppid", "name", "username", "cmdline", "memory_info", "cpu_percent",
         "num_threads", "create_time", "status"]
NCPU = psutil.cpu_count() or 1
ME = psutil.Process().username()

# psutil.process_iter keeps the Process objects between calls, so cpu_percent
# measures from the previous scan. Scans are shared so that two viewers don't
# shorten each other's interval.
_lock = threading.Lock()
_snapshot: list[dict] = []
_taken = 0.0


def _display_name(info: dict) -> str:
    # Kernel threads are children of kthreadd (pid 2); each has its own name.
    if info["pid"] == 2 or info["ppid"] == 2:
        return "kernel threads"
    name = info["name"] or "?"
    cmd = info["cmdline"] or []
    # The kernel cuts names to 15 characters; the command line has the whole one.
    if len(name) >= 15 and cmd:
        full = Path(cmd[0].split(" ")[0]).name
        if full.startswith(name):
            return full
    return name


def _scan() -> list[dict]:
    global _snapshot, _taken
    with _lock:
        if time.monotonic() - _taken < 1.0:
            return _snapshot
        procs = []
        for p in psutil.process_iter(ATTRS, ad_value=None):
            info = p.info
            if info["pid"] == 0:
                continue
            mem = info["memory_info"]
            procs.append({
                "pid": info["pid"],
                "name": _display_name(info),
                "user": info["username"] or "?",
                "cpu": (info["cpu_percent"] or 0.0) / NCPU,
                "mem": mem.rss if mem else 0,
                "threads": info["num_threads"] or 0,
                "started": info["create_time"],
                "status": info["status"],
                "cmdline": " ".join(info["cmdline"] or []),
            })
        _snapshot, _taken = procs, time.monotonic()
        return procs


@router.get("/list")
def list_processes():
    groups: dict[str, dict] = {}
    procs = _scan()
    for p in procs:
        g = groups.setdefault(p["name"], {
            "name": p["name"], "count": 0, "cpu": 0.0, "mem": 0, "locked": True,
        })
        g["count"] += 1
        g["cpu"] += p["cpu"]
        g["mem"] += p["mem"]
        if p["user"] == ME:
            g["locked"] = False
    return {
        "processes": len(procs),
        "groups": [{**g, "cpu": round(g["cpu"], 1)} for g in groups.values()],
    }


@router.get("/group")
def group(name: str):
    procs = [p for p in _scan() if p["name"] == name]
    procs.sort(key=lambda p: (-p["cpu"], -p["mem"]))
    return {
        "name": name,
        "me": ME,
        "procs": [{**p, "cpu": round(p["cpu"], 1)} for p in procs],
    }
