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
    assert "Messages:** 2, 1 used for the summary" in summary

    # A saved session can be summarized again later.
    assert cli.main(["--summarize", str(folder), "--no-ai"]) == 0
    assert "Chat summary: somechannel" in capsys.readouterr().out


def test_message_sentiment():
    from twitch_stream_summary.summary import message_sentiment

    assert message_sentiment("that was awesome lol") == 1
    assert message_sentiment("this is so boring") == -1
    assert message_sentiment("not good at all") == -1
    assert message_sentiment("isn't bad honestly") == 1
    assert message_sentiment("going to get food") == 0
    assert message_sentiment("love you <3") == 1


def test_sentiment_in_summary_with_phases():
    texts = ["this is great fun"] * 4 + ["what game is this"] * 4 + ["so boring and bad"] * 4
    msgs = [msg(t, user=f"viewer{i}", sec=i) for i, t in enumerate(texts)]
    stats = compute_stats(msgs)
    s = stats["sentiment"]
    assert s["overall"]["positive"] == 4 and s["overall"]["negative"] == 4
    assert [p["label"] for p in s["phases"]] == ["Very positive", "Neutral", "Very negative"]
    out = format_stats("test", stats)
    assert "## Overall sentiment" in out and "| End | Very negative |" in out


def test_ctrl_c_stops_cleanly_and_writes_summary(tmp_path):
    import signal

    def fake_read_chat(channel):
        yield msg("first message here", "a")
        signal.raise_signal(signal.SIGINT)  # what pressing Ctrl+C does
        yield None
        yield msg("arrived after stop", "b")

    original = cli.read_chat
    cli.read_chat = fake_read_chat
    try:
        assert cli.main(["somechannel", "--out", str(tmp_path), "--no-ai"]) == 0
    finally:
        cli.read_chat = original
    (folder,) = (tmp_path / "somechannel").iterdir()
    assert (folder / "summary.md").exists()
    assert "arrived after stop" not in (folder / "chat.txt").read_text(encoding="utf-8")
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_bots_and_repeated_automated_messages_are_skipped():
    from twitch_stream_summary.summary import split_bots, summary_messages

    msgs = [
        msg("@viewerone Has their raid pants on!", "BigAng210", 0),
        msg("hello chat how is everyone", "BigAng210", 1),
        msg("@viewertwo Has their raid pants on!", "BigAng210", 2),
        msg("@someone has ate their daily taco! You've ate 83 tacos", "BigAng210", 3),
        msg("@viewerthree Has their raid pants on!", "BigAng210", 4),
        msg("Gift a sub to get a badge next to your name", "Fossabot", 5),
        msg("!commands are listed in the panels", "Nightbot", 6),
        msg("raid pants are the best pants", "viewerone", 7),
        msg("my custom helper says hi", "MyChannelBot", 8),
    ]
    people, bots = split_bots(msgs)
    assert [m.text for m in people] == [
        "hello chat how is everyone",
        "@someone has ate their daily taco! You've ate 83 tacos",
        "raid pants are the best pants",
    ]
    assert len(bots) == 6
    assert len(summary_messages(msgs)) == 3

    stats = compute_stats(msgs)
    assert stats["bots"] == 6 and stats["kept"] == 3
    assert dict(stats["top_chatters"]) == {"BigAng210": 2, "viewerone": 1}
    assert "6 from bots, the channel's own account" in format_stats("bigang210", stats)

    # Naming the channel also skips the channel's own account.
    people, _ = split_bots(msgs, channel="bigang210")
    assert [m.user for m in people] == ["viewerone"]
    assert compute_stats(msgs, channel="bigang210")["bots"] == 8


def test_emotes_tag_from_live_chat():
    line = (
        "@display-name=Fan;emotes=25:0-4,17-21/30259:6-12;tmi-sent-ts=1765396800000 "
        ":fan!fan@fan.tmi.twitch.tv PRIVMSG #chan :Kappa HeyGuys hi Kappa"
    )
    m = parse_privmsg(line)
    assert m.emotes == ["Kappa", "HeyGuys", "Kappa"]
    assert ChatMessage.from_dict(m.to_dict()).emotes == m.emotes
    # Sessions saved before emotes were recorded still load.
    old = {"time": T0.isoformat(), "user": "a", "text": "hi"}
    assert ChatMessage.from_dict(old).emotes == []


def test_emotes_counted_separately_from_words():
    msgs = [
        msg("bigang21Xmasraver raid time bigang21Xmasraver", "a", 0),
        msg("CurseLit", "b", 1),  # one-word emote message: counts as an emote, not for the summary
        msg("love the raid Clap", "c", 2),
        msg("we clap for raid", "d", 3),
        msg("tagged ourEmote here", "e", 4),
    ]
    msgs[0].emotes = ["bigang21Xmasraver", "bigang21Xmasraver"]  # labeled by Twitch
    msgs[4].emotes = ["ourEmote"]
    stats = compute_stats(msgs)
    words = dict(stats["top_words"])
    emotes = dict(stats["top_emotes"])
    assert emotes == {"bigang21Xmasraver": 2, "CurseLit": 1, "Clap": 1, "ourEmote": 1}
    assert words["raid"] == 3 and words["clap"] == 1
    assert "bigang21xmasraver" not in words and "ouremote" not in words
    assert "## Most used emotes" in format_stats("chan", stats)
