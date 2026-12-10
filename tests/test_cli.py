from twitch_stream_summary.cli import main


def test_main_runs(capsys):
    assert main([]) == 0
    assert "TwitchStreamSummary" in capsys.readouterr().out
