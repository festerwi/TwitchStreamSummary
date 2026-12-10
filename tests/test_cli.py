from datetime import datetime, timedelta, timezone

from twitch_stream_summary import cli
from twitch_stream_summary.chat import ChatMessage, normalize_channel, parse_privmsg
from twitch_stream_summary.summary import compute_stats, filter_messages, format_stats, is_meaningful

T0 = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)


def msg(text, user="viewer", sec=0):
    return ChatMessage(time=T0 + timedelta(seconds=sec), user=user, text=text)


def test_parse_privmsg_with_tags():
    line = (
        "@display-name=CoolGuy;tmi-sent-ts=1765396800000 "
        ":coolguy!coolguy@coolguy.tmi.twitch.tv PRIVMSG #somechannel :hello there chat"
    )
    m = parse_privmsg(line)
    assert m.user == "CoolGuy"
    assert m.text == "hello there chat"
    assert m.time == datetime.fromtimestamp(1765396800, tz=timezone.utc)


def test_parse_ignores_other_commands():
    assert parse_privmsg(":tmi.twitch.tv 001 justinfan123 :Welcome, GLHF!") is None
    assert parse_privmsg("PING :tmi.twitch.tv") is None


def test_normalize_channel():
    assert normalize_channel("  #Shroud ") == "shroud"
    assert normalize_channel("https://www.twitch.tv/Shroud/videos") == "shroud"


def test_one_word_messages_are_skipped_except_yes_no_maybe():
    assert not is_meaningful("LUL")
    assert not is_meaningful("   ")
    assert is_meaningful("Yes!")
    assert is_meaningful("no")
    assert is_meaningful("MAYBE?")
    assert is_meaningful("great play")
    kept = filter_messages([msg("KEKW"), msg("yes"), msg("that boss was hard")])
    assert [m.text for m in kept] == ["yes", "that boss was hard"]


def test_stats_use_filtered_words():
    msgs = [msg("pog", sec=0), msg("boss fight boss", "a", 10), msg("boss is hard", "b", 70)]
    stats = compute_stats(msgs)
    assert stats["count"] == 3 and stats["kept"] == 2 and stats["chatters"] == 3
    assert stats["top_words"][0] == ("boss", 3)
    assert "pog" not in dict(stats["top_words"])
    assert "Chat summary: test" in format_stats("test", stats)


def test_session_folder_is_timestamped(tmp_path):
    folder = cli.session_folder(tmp_path, "shroud", datetime(2026, 12, 10, 21, 5, 9))
    assert folder == tmp_path / "shroud" / "2026-12-10_21-05-09"
    assert folder.is_dir()


def test_prompts_for_channel_and_saves_session(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt: "SomeChannel")

    def fake_read_chat(channel):
        assert channel == "somechannel"
        yield msg("hello everyone", "a")
        yield None
        yield msg("GG", "b", 5)
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "read_chat", fake_read_chat)
    assert cli.main(["--out", str(tmp_path), "--no-ai"]) == 0

    (channel_folder,) = tmp_path.iterdir()
    assert channel_folder.name == "somechannel"
    (folder,) = channel_folder.iterdir()
    assert len((folder / "chat.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert "hello everyone" in (folder / "chat.txt").read_text(encoding="utf-8")
    summary = (folder / "summary.md").read_text(encoding="utf-8")
    assert "Messages:** 2 (1 used" in summary

    # A saved session can be summarized again later.
    assert cli.main(["--summarize", str(folder), "--no-ai"]) == 0
    assert "Chat summary: somechannel" in capsys.readouterr().out
