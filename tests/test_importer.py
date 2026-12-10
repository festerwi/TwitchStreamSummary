import json
from datetime import datetime, timezone

import pytest

from twitch_stream_summary import cli
from twitch_stream_summary.importer import load_chat_file

TWITCHDOWNLOADER = {
    "FileInfo": {"Version": {"Major": 1, "Minor": 4, "Patch": 0}},
    "streamer": {"name": "BigAng210", "id": 12345, "login": "bigang210"},
    "video": {"title": "Late night ranked", "id": "999", "created_at": "2026-12-09T02:00:00Z", "length": 7200},
    "comments": [
        {
            "_id": "b",
            "created_at": "2026-12-09T02:05:00.5Z",
            "content_offset_seconds": 300.5,
            "commenter": {"display_name": "ViewerTwo", "name": "viewertwo"},
            "message": {"body": "LUL", "fragments": [{"text": "LUL", "emoticon": {"emoticon_id": "425618"}}]},
        },
        {
            "_id": "a",
            "created_at": "2026-12-09T02:01:00Z",
            "content_offset_seconds": 60,
            "commenter": {"display_name": "ViewerOne", "name": "viewerone"},
            "message": {"body": "is the new patch out yet", "fragments": []},
        },
    ],
    "embeddedData": None,
}

CHAT_DOWNLOADER = [
    {
        "message": "anyone else lagging",
        "timestamp": 1765245660000000,
        "time_in_seconds": 60,
        "author": {"name": "viewerone", "display_name": "ViewerOne"},
    },
    {
        "message": "maybe Kappa Kappa",
        "timestamp": 1765245720000000,
        "author": {"name": "viewertwo"},
        "emotes": [{"id": "25", "name": "Kappa", "locations": ["6-10", "12-16"]}],
    },
]


def write(tmp_path, data, name="chat.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_twitchdownloader_file(tmp_path):
    chat = load_chat_file(write(tmp_path, TWITCHDOWNLOADER))
    assert chat.channel == "bigang210"
    assert chat.title == "Late night ranked"
    assert chat.started == datetime(2026, 12, 9, 2, 0, tzinfo=timezone.utc)
    assert [(m.user, m.text) for m in chat.messages] == [
        ("ViewerOne", "is the new patch out yet"),
        ("ViewerTwo", "LUL"),
    ]
    assert chat.messages[1].emotes == ["LUL"]


def test_chat_downloader_file(tmp_path):
    chat = load_chat_file(write(tmp_path, CHAT_DOWNLOADER))
    assert chat.channel is None
    assert [(m.user, m.text) for m in chat.messages] == [("ViewerOne", "anyone else lagging"), ("viewertwo", "maybe Kappa Kappa")]
    assert chat.started == datetime.fromtimestamp(1765245660, tz=timezone.utc)
    assert chat.messages[1].emotes == ["Kappa", "Kappa"]


def test_unknown_file_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        load_chat_file(write(tmp_path, {"something": "else"}))


def test_import_saves_under_channel_and_broadcast_time(tmp_path):
    out = tmp_path / "chats"
    assert cli.main(["--import", str(write(tmp_path, TWITCHDOWNLOADER)), "--out", str(out), "--no-ai"]) == 0
    (channel_folder,) = out.iterdir()
    assert channel_folder.name == "bigang210"
    (folder,) = channel_folder.iterdir()
    expected = datetime(2026, 12, 9, 2, 0, tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d_%H-%M-%S")
    assert folder.name == expected
    assert len((folder / "chat.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert "Messages:** 2, 1 used for the summary" in (folder / "summary.md").read_text(encoding="utf-8")

    # Importing the same file again replaces that session instead of failing.
    assert cli.main(["--import", str(write(tmp_path, TWITCHDOWNLOADER)), "--out", str(out), "--no-ai"]) == 0
    assert len(list(channel_folder.iterdir())) == 1


def test_import_without_channel_in_file_asks(tmp_path, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt: "bigang210")
    out = tmp_path / "chats"
    assert cli.main(["--import", str(write(tmp_path, CHAT_DOWNLOADER)), "--out", str(out), "--no-ai"]) == 0
    assert (out / "bigang210").is_dir()


def test_import_uses_channel_argument(tmp_path):
    out = tmp_path / "chats"
    path = write(tmp_path, CHAT_DOWNLOADER)
    assert cli.main(["SomeChannel", "--import", str(path), "--out", str(out), "--no-ai"]) == 0
    assert (out / "somechannel").is_dir()
