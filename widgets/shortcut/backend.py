import os
import re
import select
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter()

ICON_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


class LaunchRequest(BaseModel):
    path: str


def _command(target: str) -> list[str] | str:
    """A list is run directly, a string is run by the shell."""
    if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*://", target):
        return ["xdg-open", target]
    path = Path(target).expanduser()
    if path.is_absolute() and path.exists():
        if path.suffix == ".desktop":
            return ["gio", "launch", str(path)]
        if path.is_file() and os.access(path, os.X_OK):
            return [str(path)]
        return ["xdg-open", str(path)]
    return target


def _start_placer() -> subprocess.Popen | None:
    """Start place.py, which keeps the launched app's windows off the dashboard.
    It has to note the open windows before the launch, so wait until it's ready."""
    try:
        placer = subprocess.Popen(
            ["python3", str(Path(__file__).parent / "place.py")],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None  # launching still works, the window just isn't moved
    select.select([placer.stdout], [], [], 2)
    placer.stdout.close()
    return placer


@router.post("/launch")
def launch(req: LaunchRequest):
    target = req.path.strip()
    if not target:
        raise HTTPException(status_code=400, detail="no launch path set")
    command = _command(target)
    placer = _start_placer()
    try:
        proc = subprocess.Popen(
            command,
            shell=isinstance(command, str),
            cwd=Path.home(),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as e:
        if placer:
            placer.kill()
        raise HTTPException(status_code=500, detail=str(e))
    # Catch things that fail straight away, such as a missing program
    try:
        code = proc.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        code = 0
    if code != 0:
        if placer:
            placer.kill()
        raise HTTPException(status_code=500, detail=f"exited with code {code}")
    return {"status": "ok"}


@router.get("/icon")
def icon(path: str):
    file = Path(path).expanduser()
    kind = ICON_TYPES.get(file.suffix.lower())
    if not kind or not file.is_absolute() or not file.is_file():
        raise HTTPException(status_code=404)
    # The sandbox keeps scripts in an SVG from running if it is opened as a page
    return FileResponse(file, media_type=kind, headers={"Content-Security-Policy": "sandbox"})
