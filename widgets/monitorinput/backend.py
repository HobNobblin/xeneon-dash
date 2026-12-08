"""Switch a monitor's input source over DDC/CI (VCP feature 0x60) with ddcutil.

On Dell monitors with a built-in KVM the USB peripherals follow the input,
as long as each input is paired with its USB upstream port in the monitor's menu.
"""

import asyncio
import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

# VCP 0x60 values used by Dell UltraSharp monitors
INPUTS = [
    {"id": "usbc",  "label": "USB-C",  "code": 0x1B},
    {"id": "dp",    "label": "DP",     "code": 0x0F},
    {"id": "hdmi1", "label": "HDMI 1", "code": 0x11},
    {"id": "hdmi2", "label": "HDMI 2", "code": 0x12},
]
BY_ID = {i["id"]: i for i in INPUTS}

# DDC is slow and a bus can only take one transaction at a time
_lock = asyncio.Lock()
_buses: dict[str, int] = {}   # model match -> i2c bus


class InputRequest(BaseModel):
    input: str
    monitor: str = ""


async def _ddcutil(*args: str, timeout: float = 15) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ddcutil", *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="ddcutil is not installed")
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise HTTPException(status_code=504, detail="ddcutil timed out")
    if proc.returncode != 0:
        raise HTTPException(status_code=503, detail=(err or out).decode().strip())
    return out.decode()


async def _bus(monitor: str) -> int:
    match = (monitor or "U34").strip().lower()
    if match in _buses:
        return _buses[match]
    out = await _ddcutil("detect", "--brief")
    # Blocks start with "Display N", then "I2C bus: /dev/i2c-N" ... "Monitor: DEL:DELL U3423WE:SERIAL"
    for block in re.split(r"\n\s*\n", out):
        if not block.lstrip().startswith("Display"):
            continue
        bus = re.search(r"/dev/i2c-(\d+)", block)
        model = re.search(r"Monitor:\s*(.+)", block)
        if bus and model and match in model.group(1).lower():
            _buses[match] = int(bus.group(1))
            return _buses[match]
    raise HTTPException(status_code=404, detail=f"no DDC/CI monitor matching {match!r}")


async def _run(monitor: str, *args: str) -> str:
    async with _lock:
        bus = await _bus(monitor)
        try:
            return await _ddcutil("--bus", str(bus), *args)
        except HTTPException:
            # The bus number can change after a replug or reboot; look it up again next time
            _buses.pop((monitor or "U34").strip().lower(), None)
            raise


@router.get("/state")
async def state(monitor: str = ""):
    # "VCP 60 SNC x0f"
    out = await _run(monitor, "getvcp", "60", "--brief")
    m = re.search(r"VCP 60 \w+ x([0-9a-f]+)", out, re.I)
    if not m:
        raise HTTPException(status_code=503, detail=f"unexpected ddcutil output: {out!r}")
    code = int(m.group(1), 16) & 0xFF
    current = next((i["id"] for i in INPUTS if i["code"] == code), None)
    return {"inputs": [{"id": i["id"], "label": i["label"]} for i in INPUTS],
            "current": current, "code": code}


@router.post("/input")
async def set_input(req: InputRequest):
    target = BY_ID.get(req.input)
    if not target:
        raise HTTPException(status_code=400, detail=f"unknown input {req.input!r}")
    await _run(req.monitor, "setvcp", "60", f"0x{target['code']:02x}")
    return {"status": "ok"}
