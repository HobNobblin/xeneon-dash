"""Moves windows that a launch opens or raises to the primary monitor, so they
don't end up hidden behind the dashboard.

Run with the system Python (needs GTK, like core/kiosk.py). Prints "ready" once
it has noted the windows that are already open, then watches for a while.
"""
import time

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib

WATCH_SECONDS  = 30  # slow apps can take a while to open a window
SETTLE_SECONDS = 4   # apps may restore an old position after opening
POLL_MS = 200
TYPES = (Gdk.WindowTypeHint.NORMAL, Gdk.WindowTypeHint.DIALOG)

display = Gdk.Display.get_default()
screen  = display.get_default_screen()
primary = display.get_primary_monitor() or display.get_monitor(0)


def stack() -> dict:
    return {w.get_xid(): w for w in screen.get_window_stack() or []}


def active() -> int | None:
    w = screen.get_active_window()
    return w.get_xid() if w else None


def is_off_primary(r) -> bool:
    g = primary.get_geometry()
    cx, cy = r.x + r.width // 2, r.y + r.height // 2
    return not (g.x <= cx < g.x + g.width and g.y <= cy < g.y + g.height)


def move_to_primary(win):
    if win.get_type_hint() not in TYPES:
        return
    r = win.get_frame_extents()
    if not is_off_primary(r):
        return
    here = display.get_monitor_at_point(r.x + r.width // 2, r.y + r.height // 2).get_workarea()
    filled = r.width >= 0.95 * here.width and r.height >= 0.95 * here.height
    area = primary.get_workarea()
    if filled:
        win.unmaximize()  # a maximized window can't be moved
    win.move(area.x + max(0, (area.width - r.width) // 2),
             area.y + max(0, (area.height - r.height) // 2))
    if filled:
        win.maximize()
    display.flush()


def main():
    known = stack().keys()
    last_active = active()
    until = {}  # window id -> when to stop correcting it
    end = time.monotonic() + WATCH_SECONDS
    loop = GLib.MainLoop()
    print("ready", flush=True)

    def poll():
        nonlocal known, last_active
        now = time.monotonic()
        windows = stack()
        for xid in until.keys() - windows.keys():
            del until[xid]
        for xid in windows.keys() - known:
            until[xid] = now + SETTLE_SECONDS
        known = windows.keys()  # ids of closed windows can be reused
        # An app that was already running is raised rather than opened
        current = active()
        if current != last_active:
            last_active = current
            if current in windows:
                until.setdefault(current, now + SETTLE_SECONDS)
        for xid, stop in until.items():
            if now < stop:
                Gdk.error_trap_push()  # the window may close at any moment
                try:
                    move_to_primary(windows[xid])
                finally:
                    Gdk.error_trap_pop_ignored()
        if now > end:
            loop.quit()
            return False
        return True

    GLib.timeout_add(POLL_MS, poll)
    loop.run()


main()
