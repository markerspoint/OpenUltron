"""Volume, media keys, brightness, clipboard, lock and power on Linux.

Fake command-line tools on PATH write down how they were called.
"""

from __future__ import annotations

import sys

import pytest

from ultron.server import assistant_tools, linux_tools

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux-only paths"
)


@pytest.fixture
def tools(monkeypatch, tmp_path):
    """add(name, script) puts a fake tool on an empty PATH; calls() lists runs."""
    log = tmp_path / "calls.txt"
    log.touch()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    monkeypatch.setenv("PATH", str(bin_))
    monkeypatch.setattr(linux_tools.time, "sleep", lambda _s: None)

    def add(name: str, script: str = "exit 0") -> None:
        exe = bin_ / name
        exe.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n{script}\n')
        exe.chmod(0o755)

    add.calls = lambda: log.read_text().splitlines()
    return add


def media(action, **args):
    return assistant_tools.run("media_control", {"action": action, **args}, "")


def test_volume_uses_pipewire_first(tools):
    tools("wpctl")
    tools("pactl")
    assert media("set_volume", level=30) == "Volume set to 30%."
    assert media("set_volume", level=900) == "Volume set to 100%."
    assert media("volume_up", level="a bit") == "Volume up 10%."
    assert media("volume down") == "Volume down 10%."
    assert media("mute") == "Done: mute."
    assert tools.calls() == [
        "wpctl set-volume @DEFAULT_AUDIO_SINK@ 30%",
        "wpctl set-volume @DEFAULT_AUDIO_SINK@ 100%",
        "wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 10%+",
        "wpctl set-volume -l 1 @DEFAULT_AUDIO_SINK@ 10%-",
        "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
    ]


def test_volume_falls_back_to_pulseaudio_and_stops_at_100(tools):
    tools("wpctl", "exit 1")
    tools("pactl", 'echo "Volume: front-left: 62259 / 95% / -1.34 dB"')
    assert media("volume_up") == "Volume up 10%."
    assert tools.calls()[-1] == "pactl set-sink-volume @DEFAULT_SINK@ 100%"


def test_volume_says_so_when_no_speaker_answers(tools):
    tools("pactl", "exit 1")
    for action in ("set_volume", "volume_up", "mute"):
        assert "couldn't change the volume" in media(action, level=5)


def test_media_keys(tools):
    tools("playerctl")
    for action in ("play_pause", "next", "previous", "stop"):
        assert media(action).startswith("Done")
    assert tools.calls() == [
        "playerctl play-pause",
        "playerctl next",
        "playerctl previous",
        "playerctl stop",
    ]
    tools("playerctl", "exit 1")  # what it does with no player open
    assert "no music or video player" in media("play_pause")
    assert media("explode") == "Unknown media action explode."


def test_brightness_never_turns_the_screen_off(tools):
    tools("brightnessctl")
    run = assistant_tools.run
    assert run("set_brightness", {"level": 0}, "") == "Brightness set to 1%."
    assert tools.calls() == ["brightnessctl --class=backlight set 1%"]
    tools("brightnessctl", "exit 1")  # a desktop monitor has no backlight device
    assert "doesn't allow" in run("set_brightness", {"level": 50}, "")


def test_missing_tools_are_named(tools):
    assert "wpctl or pactl" in media("volume_up")
    assert "playerctl" in media("next")
    assert "brightnessctl" in assistant_tools.run("set_brightness", {"level": 5}, "")


def test_clipboard_on_wayland_then_x11(tools, monkeypatch):
    def read(said="what did I copy"):
        return assistant_tools.run("read_clipboard", {}, said)

    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setenv("DISPLAY", ":0")
    assert "wl-clipboard" in read()  # no tool installed
    tools("wl-paste", "echo 'olá 👋'")
    tools("xclip", "echo from x11")
    assert read()["data"] == "olá 👋"
    tools("wl-paste", "exit 1")
    assert read()["data"] == "from x11"
    tools("xclip", "exit 1")
    assert "no text" in read()["data"]
    before = tools.calls()
    assert read(said="open notepad").startswith("Only")  # the gate still holds
    assert tools.calls() == before


def test_lock_only_claims_what_the_session_reports(tools):
    def lock():
        return assistant_tools.run("lock_pc", {}, "")

    tools("loginctl", '[ "$1" = show-session ] && echo LockedHint=yes; exit 0')
    assert lock() == "PC locked."
    tools("loginctl", '[ "$1" = show-session ] && echo LockedHint=no; exit 0')
    assert lock().startswith("I asked your desktop to lock")
    tools("loginctl", "exit 1")
    assert "couldn't lock" in lock()


def test_power_waits_for_a_yes_then_uses_systemctl(tools):
    tools("systemctl")
    asked = assistant_tools.run("power", {"action": "shutdown"}, "shut down")
    assert "confirm" in asked and tools.calls() == []
    for action, verb in (
        ("sleep", "suspend"),
        ("restart", "reboot"),
        ("shut down", "poweroff"),
    ):
        assistant_tools.execute("power", {"action": action})
        assert tools.calls()[-1] == f"systemctl {verb}"
    tools("systemctl", "exit 1")
    refused = assistant_tools.execute("power", {"action": "restart"})
    assert "couldn't restart" in refused
