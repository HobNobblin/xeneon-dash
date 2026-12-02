import asyncio
import json
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter()

PREFIX = "org.mpris.MediaPlayer2."
PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"

METHODS = {"playpause": "PlayPause", "next": "Next", "previous": "Previous"}


class ControlRequest(BaseModel):
    player: str
    action: Literal["playpause", "next", "previous"]


async def _busctl(*args: str) -> dict | list | None:
    proc = await asyncio.create_subprocess_exec(
        "busctl", "--user", "--json=short", "--timeout=2", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(err.decode().strip())
    return json.loads(out) if out.strip() else None


def _unwrap(props: dict) -> dict:
    return {k: v.get("data") for k, v in props.items()}


async def _names() -> list[str]:
    reply = await _busctl("call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                          "org.freedesktop.DBus", "ListNames")
    return sorted(n for n in reply["data"][0] if n.startswith(PREFIX))


async def _read(name: str) -> dict | None:
    try:
        reply = await _busctl("call", name, PATH, "org.freedesktop.DBus.Properties",
                              "GetAll", "s", PLAYER)
    except RuntimeError:
        return None  # the player quit or isn't answering
    props = _unwrap(reply["data"][0])
    meta = _unwrap(props.get("Metadata") or {})
    artists = meta.get("xesam:artist") or []
    return {
        "player":       name,
        "name":         name[len(PREFIX):].split(".")[0],
        "status":       props.get("PlaybackStatus", "Stopped"),
        "title":        meta.get("xesam:title") or "",
        "artist":       ", ".join(artists) if isinstance(artists, list) else artists,
        "album":        meta.get("xesam:album") or "",
        "art":          meta.get("mpris:artUrl") or "",
        "length":       int(meta.get("mpris:length") or 0) / 1e6,
        "position":     (props.get("Position") or 0) / 1e6,
        "can_play":     bool(props.get("CanPlay") or props.get("CanPause")),
        "can_next":     bool(props.get("CanGoNext")),
        "can_previous": bool(props.get("CanGoPrevious")),
    }


@router.get("/players")
async def players():
    """Players with something loaded, playing ones first."""
    try:
        names = await _names()
    except (OSError, RuntimeError) as e:
        raise HTTPException(status_code=503, detail=str(e))
    found = [p for p in await asyncio.gather(*map(_read, names)) if p]
    found = [p for p in found if p["title"] or p["status"] != "Stopped"]
    order = {"Playing": 0, "Paused": 1}
    return sorted(found, key=lambda p: order.get(p["status"], 2))


@router.post("/control")
async def control(req: ControlRequest):
    try:
        if req.player not in await _names():
            raise HTTPException(status_code=404, detail="player not found")
        await _busctl("call", req.player, PATH, PLAYER, METHODS[req.action])
    except (OSError, RuntimeError) as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"status": "ok"}


@router.get("/art")
async def art(player: str):
    """Cover art that a player exposes as a local file, which a page can't load itself."""
    try:
        state = await _read(player) if player in await _names() else None
    except (OSError, RuntimeError):
        state = None
    url = urlparse(state["art"]) if state else None
    if not url or url.scheme != "file":
        raise HTTPException(status_code=404)
    path = Path(unquote(url.path))
    try:
        with path.open("rb") as f:
            head = f.read(12)
    except OSError:
        raise HTTPException(status_code=404)
    if head.startswith(b"\x89PNG"):
        kind = "image/png"
    elif head.startswith(b"\xff\xd8"):
        kind = "image/jpeg"
    elif head[:4] == b"RIFF" and head[8:] == b"WEBP":
        kind = "image/webp"
    else:
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "no-store"})
