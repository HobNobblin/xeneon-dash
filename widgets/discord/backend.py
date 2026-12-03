"""Collects the desktop notifications Discord sends, by watching the session bus.

Discord shows a notification through org.freedesktop.Notifications.Notify; we
listen in with `busctl monitor` (which only sees calls on this user's own bus)
and keep the most recent ones in memory.
"""
import asyncio
import ctypes
import html
import json
import os
import re
import struct
import time
import zlib
from collections import deque

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

router = APIRouter()

MATCH = "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
KEEP = 50
RETRY_SECONDS = 5

_items: deque[dict] = deque(maxlen=KEEP)
_images: dict[int, bytes] = {}
_next_id = 1
_error: str | None = None
_task: asyncio.Task | None = None
_sender_is_discord: dict[str, bool] = {}

PR_SET_PDEATHSIG = 1


def _die_with_server() -> None:
    """Runs in the monitor process: exit when the server does, rather than linger."""
    ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, 15)


def _png(width, height, stride, has_alpha, bits, channels, data) -> bytes | None:
    """Encode the raw pixels of an image-data hint as a PNG."""
    if bits != 8 or channels not in (3, 4) or width <= 0 or height <= 0:
        return None
    raw = bytes(data)
    row = width * channels
    if len(raw) < stride * (height - 1) + row:
        return None
    rows = b"".join(b"\0" + raw[y * stride:y * stride + row] for y in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", width, height, 8, 6 if channels == 4 else 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _image(app_icon: str, hints: dict) -> bytes | None:
    for key in ("image-data", "image_data", "icon_data"):
        value = (hints.get(key) or {}).get("data")
        if isinstance(value, list) and len(value) == 7:
            try:
                return _png(*value)
            except (TypeError, ValueError, struct.error):
                pass
    for path in ((hints.get("image-path") or {}).get("data"), app_icon):
        if isinstance(path, str) and path.startswith("file://"):
            path = path[7:]
        if isinstance(path, str) and path.startswith("/") and path.lower().endswith(".png"):
            try:
                with open(path, "rb") as f:
                    data = f.read(4 * 1024 * 1024)
                if data.startswith(b"\x89PNG"):
                    return data
            except OSError:
                pass
    return None


def _plain(text: str) -> str:
    """Notification bodies may carry simple markup; show them as plain text."""
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


async def _from_discord(sender: str, app_name: str) -> bool:
    if "discord" in app_name.lower():
        return True
    if sender not in _sender_is_discord:
        found = False
        try:
            proc = await asyncio.create_subprocess_exec(
                "busctl", "--user", "--json=short", "--timeout=2", "call",
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "GetConnectionUnixProcessID", "s", sender,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await proc.communicate()
            pid = json.loads(out)["data"][0]
            found = "discord" in os.readlink(f"/proc/{pid}/exe").lower()
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            pass
        if len(_sender_is_discord) > 200:
            _sender_is_discord.clear()
        _sender_is_discord[sender] = found
    return _sender_is_discord[sender]


async def _record(message: dict) -> None:
    global _next_id
    payload = message.get("payload") or {}
    if payload.get("type") != "susssasa{sv}i":
        return
    app_name, _replaces, app_icon, summary, body, _actions, hints, _timeout = payload["data"]
    if not await _from_discord(message.get("sender", ""), app_name):
        return
    item_id = _next_id
    _next_id += 1
    image = _image(app_icon, hints or {})
    if image:
        _images[item_id] = image
    if len(_items) == KEEP:
        _images.pop(_items[0]["id"], None)
    _items.append({
        "id":    item_id,
        "title": _plain(summary),
        "body":  _plain(body),
        "time":  time.time(),
        "image": bool(image),
    })


async def _watch() -> None:
    global _error
    while True:
        try:
            proc = await asyncio.create_subprocess_exec(
                "busctl", "--user", "--json=short", "monitor", "--match", MATCH,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                limit=16 * 1024 * 1024, preexec_fn=_die_with_server,
            )
        except OSError as e:
            _error = f"can't watch notifications: {e}"
            await asyncio.sleep(RETRY_SECONDS)
            continue
        _error = None
        try:
            while line := await proc.stdout.readline():
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get("type") == "method_call":
                    await _record(message)
        except (ValueError, asyncio.LimitOverrunError):
            pass  # an oversized line; restart the monitor
        finally:
            if proc.returncode is None:
                proc.kill()
            err = (await proc.stderr.read()).decode().strip()
            await proc.wait()
        _error = f"notification monitor stopped: {err or f'exit code {proc.returncode}'}"
        await asyncio.sleep(RETRY_SECONDS)


def _ensure_watching() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(_watch())


@router.get("/notifications")
async def notifications():
    """Recent Discord notifications, newest first."""
    _ensure_watching()
    return {"items": list(reversed(_items)), "error": _error}


@router.post("/clear")
async def clear():
    _items.clear()
    _images.clear()
    return {"status": "ok"}


@router.get("/image/{item_id}")
async def image(item_id: int):
    data = _images.get(item_id)
    if data is None:
        raise HTTPException(status_code=404)
    return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400"})
