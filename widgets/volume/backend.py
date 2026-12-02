import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()

SINK = "@DEFAULT_AUDIO_SINK@"


class VolumeRequest(BaseModel):
    volume: float = Field(ge=0, le=1)


class MuteRequest(BaseModel):
    muted: bool


async def _wpctl(*args: str) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            "wpctl", *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as e:
        raise HTTPException(status_code=503, detail=str(e))
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise HTTPException(status_code=503, detail=err.decode().strip())
    return out.decode()


@router.get("/state")
async def state():
    # "Volume: 0.36" or "Volume: 0.36 [MUTED]"
    out = await _wpctl("get-volume", SINK)
    try:
        volume = float(out.split()[1])
    except (IndexError, ValueError):
        raise HTTPException(status_code=503, detail=f"unexpected wpctl output: {out!r}")
    return {"volume": volume, "muted": "[MUTED]" in out}


@router.post("/volume")
async def set_volume(req: VolumeRequest):
    await _wpctl("set-volume", SINK, f"{req.volume:.2f}")
    return {"status": "ok"}


@router.post("/mute")
async def set_mute(req: MuteRequest):
    await _wpctl("set-mute", SINK, "1" if req.muted else "0")
    return {"status": "ok"}
