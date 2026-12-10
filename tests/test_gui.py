import json
import time
import tkinter as tk

import pytest

from twitch_stream_summary import gui
from twitch_stream_summary.chat import ChatMessage
from twitch_stream_summary.cli import write_summary as real_write_summary

from test_cli import msg


@pytest.fixture(scope="module")
def tk_root():
    # One Tk interpreter for all tests: creating several in one process is unreliable on Windows.
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(tk_root, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "output_folder", lambda: tmp_path / "chats")
    monkeypatch.setattr(gui, "settings_path", lambda: tmp_path / "settings.json")
    # Never call Claude from tests.
    monkeypatch.setattr(
        gui, "write_summary", lambda folder, channel, messages, use_ai: real_write_summary(folder, channel, messages, False)
    )
    window = tk.Toplevel(tk_root)
    window.withdraw()
    a = gui.App(window)
    yield a
    if window.winfo_exists():
        window.destroy()


def pump(app, until, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.root.update()
        if until():
            return
        time.sleep(0.02)
    raise AssertionError("timed out waiting for the window")


def fake_watch(channel, folder, minutes, quiet, stop, on_message, on_error):
    messages = [msg("hello everyone in chat", "a"), msg("great stream today", "b", 1)]
    for m in messages:
        on_message(m)
    stop.wait(5)
    return messages


def test_live_channel_watch_stop_and_summary(app, monkeypatch):
    monkeypatch.setattr(gui, "is_live", lambda channel: True)
    monkeypatch.setattr(gui, "watch", fake_watch)
    app.channel_var.set("https://twitch.tv/SomeChannel")
    app.start()
    pump(app, lambda: app.count == 2)
    assert app.channel_var.get() == "somechannel"
    assert "is live" in app.status_var.get()
    assert str(app.stop_button["state"]) == "normal"
    assert "great stream today" in app.text.get("1.0", "end")

    app.stop()
    pump(app, lambda: "Summary saved" in app.status_var.get())
    assert "Chat summary: somechannel" in app.text.get("1.0", "end")
    assert str(app.start_button["state"]) == "normal"


def test_offline_channel_asks_and_can_cancel(app, monkeypatch):
    asked = []
    monkeypatch.setattr(gui, "is_live", lambda channel: False)
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda title, text: asked.append(text) or False)
    app.channel_var.set("sleepy")
    app.start()
    pump(app, lambda: asked)
    assert "isn't live right now" in asked[0]
    assert str(app.start_button["state"]) == "normal"
    assert app.stop_event is None


def test_offline_channel_watch_anyway(app, monkeypatch):
    monkeypatch.setattr(gui, "is_live", lambda channel: False)
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda title, text: True)
    monkeypatch.setattr(gui, "watch", fake_watch)
    app.channel_var.set("sleepy")
    app.start()
    pump(app, lambda: app.count == 2)
    assert "isn't live" in app.status_var.get()
    app.stop()
    pump(app, lambda: "Summary saved" in app.status_var.get())


def test_empty_channel_is_rejected(app, monkeypatch):
    shown = []
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda title, text: shown.append(text))
    app.channel_var.set("   ")
    app.start()
    assert shown and app.stop_event is None


def test_import_past_broadcast(app, monkeypatch, tmp_path):
    from test_importer import TWITCHDOWNLOADER

    path = tmp_path / "chat.json"
    path.write_text(json.dumps(TWITCHDOWNLOADER), encoding="utf-8")
    monkeypatch.setattr(gui.filedialog, "askopenfilename", lambda **kw: str(path))
    app.import_file()
    pump(app, lambda: "Summary saved" in app.status_var.get())
    assert "Chat summary: bigang210" in app.text.get("1.0", "end")
    assert (tmp_path / "chats" / "bigang210").is_dir()


def test_api_key_saved_and_loaded(app, monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(gui.simpledialog, "askstring", lambda *a, **kw: "  test-key  ")
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda *a: None)
    app.set_api_key()
    assert json.loads((tmp_path / "settings.json").read_text())["anthropic_api_key"] == "test-key"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    gui.load_api_key()
    import os

    assert os.environ["ANTHROPIC_API_KEY"] == "test-key"
