"""Tells the widget whether a site allows itself to be shown in a frame.

WebKit shows a blocked frame as a blank page with no event the widget can
see, so the response headers are checked here instead.
"""

import asyncio
import re
import urllib.error
import urllib.request

from fastapi import APIRouter

router = APIRouter()

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/605.1.15 (KHTML, like Gecko)"


def _blocked_by(headers) -> str | None:
    xfo = (headers.get("X-Frame-Options") or "").strip().lower()
    if xfo in ("deny", "sameorigin") or xfo.startswith("allow-from"):
        return f"X-Frame-Options: {xfo.upper()}"
    for csp in headers.get_all("Content-Security-Policy") or []:
        m = re.search(r"frame-ancestors([^;]*)", csp, re.I)
        if not m:
            continue
        sources = m.group(1).split()
        if "*" in sources or any("localhost" in s for s in sources):
            continue
        return "Content-Security-Policy: frame-ancestors" + (f" {' '.join(sources)}" if sources else "")
    return None


def _check(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            headers = res.headers
    except urllib.error.HTTPError as e:
        headers = e.headers
    except (urllib.error.URLError, ValueError, OSError) as e:
        # Can't tell from here (offline, local name, odd URL): let the frame try
        return {"embeddable": True, "note": str(getattr(e, "reason", e))}
    reason = _blocked_by(headers)
    return {"embeddable": reason is None, "reason": reason}


@router.get("/check")
async def check(url: str):
    if not re.match(r"https?://", url, re.I):
        return {"embeddable": True}
    return await asyncio.to_thread(_check, url)
