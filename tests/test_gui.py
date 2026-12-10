import json
import time
import tkinter as tk

import pytest

from twitch_stream_summary import gui

from conftest import live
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


def fake_watch(channel, folder, minutes, quiet, stop, on_message, on_error, on_stream, **kwargs):
    on_stream({"viewers": 4321})
    messages = [msg("hello everyone in chat", "a"), msg("great stream today", "b", 1)]
    for m in messages:
        on_message(m)
    stop.wait(5)
    return messages


def test_live_channel_watch_stop_and_summary(app, monkeypatch, fake_twitch):
    fake_twitch.streams["somechannel"] = live(title="Big stream")
    monkeypatch.setattr(gui, "watch", fake_watch)
    app.channel_var.set("https://twitch.tv/SomeChannel")
    app.start()
    pump(app, lambda: app.count == 2)
    assert app.channel_var.get() == "somechannel"
    assert "is live: Big stream" in app.status_var.get()
    assert app.viewers_var.get() == "Viewers on this channel: 4,321"
    assert str(app.stop_button["state"]) == "normal"
    assert "great stream today" in app.text.get("1.0", "end")

    app.stop()
    pump(app, lambda: "Summary saved" in app.status_var.get())
    assert "Chat summary: somechannel" in app.text.get("1.0", "end")
    assert str(app.start_button["state"]) == "normal"


def test_offline_channel_asks_and_can_cancel(app, monkeypatch):
    asked = []
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda title, text: asked.append(text) or False)
    app.channel_var.set("sleepy")
    app.start()
    pump(app, lambda: asked)
    assert "isn't live right now" in asked[0]
    assert str(app.start_button["state"]) == "normal"
    assert app.stop_event is None


def test_offline_channel_watch_anyway(app, monkeypatch):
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


def test_sign_in_required(tk_root, monkeypatch):
    from twitch_stream_summary import twitch_api

    twitch_api.sign_out()
    monkeypatch.setattr(gui.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(twitch_api, "finish_sign_in",
                        lambda device, cancelled: twitch_api.save_login({"access_token": "token-1", "expires_at": 4e9}) or True)
    window = tk.Toplevel(tk_root)
    window.withdraw()
    app = gui.App(window)
    assert str(app.start_button["state"]) == "disabled"
    assert str(app.import_button["state"]) == "disabled"
    assert "Sign in with Twitch" in app.status_var.get()
    app.sign_in()
    pump(app, lambda: app.signed_in)
    assert str(app.start_button["state"]) == "normal"
    window.destroy()


def test_expired_sign_in_during_live_check(app, monkeypatch):
    from twitch_stream_summary import twitch_api

    shown = []
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda title, text: shown.append(text))
    twitch_api.save_login({"access_token": "old", "refresh_token": "bad", "expires_at": 0})
    app.channel_var.set("someone")
    app.start()
    pump(app, lambda: shown)
    assert not app.signed_in and str(app.start_button["state"]) == "disabled"
