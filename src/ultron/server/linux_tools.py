"""Volume, media keys, brightness, clipboard, lock and power on Linux.

assistant_tools calls these where Windows would use user32 or PowerShell. Each one runs
a small, common command-line tool with a fixed argument list (no shell, and nothing a
model wrote except a clamped number), and returns the sentence Ultron says.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time

_SINK = "@DEFAULT_AUDIO_SINK@"  # PipeWire's name for the default speaker
_PA_SINK = "@DEFAULT_SINK@"  # PulseAudio's
_PLAYER = {
    "play_pause": "play-pause",
    "next": "next",
    "previous": "previous",
    "stop": "stop",
}
_POWER = {"sleep": "suspend", "restart": "reboot", "shut down": "poweroff"}


def _run(*cmd: str) -> str | None:
    """The command's output, or None when it is missing, fails or hangs."""
    if not shutil.which(cmd[0]):
        return None
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _need(what: str, *tools: str) -> str | None:
    """What to install when none of these tools is there, else None."""
    if any(shutil.which(t) for t in tools):
        return None
    return f"I need {' or '.join(tools)} for {what} on Linux. Install it and ask again."


def _pa_volume() -> int | None:
    found = re.search(r"(\d+)%", _run("pactl", "get-sink-volume", _PA_SINK) or "")
    return int(found.group(1)) if found else None


def _set_volume(level: int) -> bool:
    return (
        _run("wpctl", "set-volume", _SINK, f"{level}%") is not None
        or _run("pactl", "set-sink-volume", _PA_SINK, f"{level}%") is not None
    )


def _step_volume(up: bool) -> bool:
    step = "10%+" if up else "10%-"
    if _run("wpctl", "set-volume", "-l", "1", _SINK, step) is not None:
        return True
    now = _pa_volume()  # pactl has no limit of its own: "+10%" goes on past 100%
    if now is None:
        return False
    level = max(0, min(now + (10 if up else -10), 100))
    return _run("pactl", "set-sink-volume", _PA_SINK, f"{level}%") is not None


def _mute() -> bool:
    return (
        _run("wpctl", "set-mute", _SINK, "toggle") is not None
        or _run("pactl", "set-sink-mute", _PA_SINK, "toggle") is not None
    )


def media(action: str, level: int = 0) -> str:
    if action in _PLAYER:
        if missing := _need("media keys", "playerctl"):
            return missing
        if _run("playerctl", _PLAYER[action]) is None:
            return "I found no music or video player to control."
        return f"Done: {action.replace('_', ' ')}."
    if action not in ("set_volume", "volume_up", "volume_down", "mute"):
        return f"Unknown media action {action}."
    if missing := _need("the volume", "wpctl", "pactl"):
        return missing
    if action == "set_volume":
        done, say = _set_volume(level), f"Volume set to {level}%."
    elif action == "mute":
        done, say = _mute(), "Done: mute."
    else:
        up = action == "volume_up"
        done, say = _step_volume(up), f"Volume {'up' if up else 'down'} 10%."
    return say if done else "I couldn't change the volume: no speaker answered."


def brightness(level: int) -> str:
    if missing := _need("the brightness", "brightnessctl"):
        return missing
    level = max(level, 1)  # 0 turns some laptop screens fully off
    if _run("brightnessctl", "--class=backlight", "set", f"{level}%") is None:
        return "This screen doesn't allow brightness control."
    return f"Brightness set to {level}%."


def clipboard() -> str | None:
    """The copied text ("" when there is none), or None when no tool can read it."""
    tools = []
    if os.environ.get("WAYLAND_DISPLAY"):
        tools.append(("wl-paste", "--no-newline", "--type", "text"))
    if os.environ.get("DISPLAY"):
        tools.append(("xclip", "-selection", "clipboard", "-out"))
    tools = [t for t in tools if shutil.which(t[0])]
    if not tools:
        return None
    for tool in tools:  # both fail when nothing, or only a picture, is copied
        if text := _run(*tool):
            return text.strip()
    return ""


def _locked() -> bool:
    out = _run("loginctl", "show-session", "auto", "--property=LockedHint") or ""
    return out.strip() == "LockedHint=yes"


def lock() -> str:
    """Ask the desktop to lock. On Linux that is only a request: without a screen locker
    listening nothing happens, so say "locked" only when the session reports it."""
    if (
        _run("loginctl", "lock-session") is None
        and _run("loginctl", "lock-session", "auto") is None
    ):
        return "I couldn't lock the PC: this desktop didn't take the request."
    for _ in range(10):
        if _locked():
            return "PC locked."
        time.sleep(0.1)
    return (
        "I asked your desktop to lock. If the screen didn't lock, set up a screen "
        "locker that listens for it, such as hypridle or swayidle."
    )


def power(action: str) -> str:
    if _run("systemctl", _POWER[action]) is None:
        return f"I couldn't {action} the PC: the system refused."
    return "Going to sleep." if action == "sleep" else f"Okay, {action} now."
