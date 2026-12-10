# TwitchStreamSummary

Watch a Twitch channel's chat, save every message, and when you stop, get a summary of the
main ideas chat talked about.

- Reads chat anonymously: no Twitch account or Twitch API key needed.
- Each session is saved in its own timestamped folder.
- The summary skips one-word messages (emotes, "lol", "W"…) except **yes**, **no** and **maybe**.
- The written summary of main ideas comes from Claude. Without Claude credentials you still get
  the statistics (message counts, top chatters, most used words, busiest minute).

## Requirements

- Python 3.11+
- For the AI summary: Claude API access. Sign in with `ant auth login`, or set `ANTHROPIC_API_KEY`.

## Setup

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Usage

```powershell
twitch-stream-summary
```

It asks which channel to watch, then shows chat as it arrives. Press **Ctrl+C** to stop and
summarize.

Other options:

```powershell
twitch-stream-summary shroud               # skip the prompt
twitch-stream-summary shroud --minutes 30  # stop by itself after 30 minutes
twitch-stream-summary shroud --no-ai       # statistics only, no Claude call
twitch-stream-summary shroud --quiet       # don't print chat while watching
twitch-stream-summary --summarize chats\shroud_2026-12-10_20-00-00   # redo a summary
```

## Output

Each session goes in `chats\<channel>_<YYYY-MM-DD_HH-MM-SS>\`:

| File | Contents |
|---|---|
| `chat.txt` | every message, one per line: `[20:01:15] user: message` |
| `chat.jsonl` | the same messages as JSON, used by `--summarize` |
| `summary.md` | statistics and the Claude summary of main ideas |

Messages are written as they arrive, so the chat is kept even if the program is closed abruptly.

## Tests

```powershell
pytest
```
