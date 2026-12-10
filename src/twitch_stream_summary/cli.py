"""Command-line entry point."""

import argparse

from twitch_stream_summary import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twitch-stream-summary",
        description="Summarize Twitch streams.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    print("TwitchStreamSummary: nothing to do yet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
