# TwitchStreamSummary

Watch a Twitch channel's chat, save every message, and when you stop, get a summary of the
main ideas chat talked about.

- Requires signing in with Twitch (device code sign-in: the program shows a code, the user
  approves it on twitch.tv, and the program never sees their password). The sign-in is used
  with Twitch's official API to check whether a channel is live and to record its viewer count,
  title and game every minute while watching. Chat itself is read anonymously.
- Auto-stop: when a channel that was live raids out (Twitch EventSub `channel.raid`, over a
  WebSocket) or has been offline for 3 minutes, watching stops and the summary is written. The
  summary says who was raided. `--keep-watching` turns this off.
- Subs, resubs, gifted subs, bits, incoming raids and announcements are read from chat (Twitch
  IRC USERNOTICE and the bits tag), saved to `events.jsonl` and marked `***` in `chat.txt`. The
  summary totals them, with top gifters and cheerers.
- Title and game changes come from Twitch EventSub `channel.update` (saved to `changes.jsonl`)
  plus the once-a-minute samples; the summary lists them when they changed.
- Each session is saved in its own timestamped folder.
- Past broadcasts: import chat downloaded with TwitchDownloader or chat-downloader.
- The summary skips one-word messages (emotes, "lol", "W"…) except **yes**, **no** and **maybe**.
- The summary also skips chat bots (Nightbot, StreamElements, Fossabot and other known bots, plus
  any account whose name ends in "bot"), the channel's own account (streamers' accounts mostly
  post command and bot output), and repeated automated messages: when one account posts
  the same message pattern 3 or more times, ignoring @names and numbers (for example a channel's
  "@viewer has their raid pants on!"). The saved chat files still keep every message.
- Emotes are listed separately from words ("Most used emotes"). Twitch says which words are its
  own emotes, including channel emotes like `bigang21Xmasraver`. BetterTTV/FrankerFaceZ/7TV
  emotes aren't labeled by Twitch, so only a list of popular ones is recognized. Sessions saved
  before emotes were recorded show no emote list.
- The summary is written by the program itself, with no AI service, account or cost:
  - **Overview** and **Main topics**: words and two-word phrases that several different people
    used, with two real quotes each and when they came up.
  - **Busiest moments**: minutes when chat was at least twice its usual pace, and what chat was
    saying then.
  - Statistics: message counts, top chatters, most used words and emotes, busiest minute.

## Requirements

- Python 3.11+ (no other packages needed to run it)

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

The first time, it asks you to sign in with Twitch: it prints a code and opens twitch.tv in
your browser to approve it. It then asks which channel to watch and shows chat as it arrives. Press **Ctrl+C** to stop and
summarize.

Other options:

```powershell
twitch-stream-summary shroud               # skip the prompt
twitch-stream-summary --sign-out           # forget the Twitch sign-in
twitch-stream-summary shroud --keep-watching  # don't stop by itself when the stream ends
twitch-stream-summary shroud --minutes 30  # stop by itself after 30 minutes
twitch-stream-summary shroud --quiet       # don't print chat while watching
twitch-stream-summary --summarize chats\shroud\2026-12-10_20-00-00   # redo a summary
```

## Past broadcasts

Twitch's official API can't fetch chat from past broadcasts, so this program doesn't download
it. Instead, download the chat with one of these free tools, then import the file:

- [TwitchDownloader](https://github.com/lay295/TwitchDownloader) (Windows app or command line):

  ```powershell
  TwitchDownloaderCLI chatdownload --id 123456789 -o chat.json
  ```

- [chat-downloader](https://github.com/xenova/chat-downloader) (Python):

  ```powershell
  pip install chat-downloader
  chat_downloader https://www.twitch.tv/videos/123456789 --output chat.json
  ```

The number is the ID in the broadcast's link, `https://www.twitch.tv/videos/123456789`. These
tools use Twitch's unofficial chat replay interface, so they can stop working if Twitch changes
it. They only work while the broadcast is still saved on Twitch, usually 7 days, or about 60 for
partners.

Then import it:

```powershell
twitch-stream-summary --import chat.json
```

The session is saved in `chats\<channel>\<date-time the broadcast started>\`, the same way as
live sessions. TwitchDownloader files include the channel name. For chat-downloader files, give
the channel (`twitch-stream-summary bigang210 --import chat.json`) or the program asks for it.
Importing the same broadcast again replaces its earlier session.

## Output

Each channel gets its own folder, and each session a timestamped folder inside it:

```
chats\
  shroud\
    2026-12-10_20-00-00\
    2026-12-11_19-30-12\
  xqc\
    2026-12-10_11-04-09\
```

Each session folder holds:

| File | Contents |
|---|---|
| `chat.txt` | every message, one per line: `[20:01:15] user: message`; subs, gifts, cheers and raids marked `***` |
| `chat.jsonl` | the same messages as JSON, used by `--summarize` |
| `events.jsonl` | subs, gifts, bits, incoming raids and announcements from chat |
| `stream.jsonl` | viewer count, title and game, once a minute while live |
| `changes.jsonl` | title/game changes as Twitch reported them |
| `raid.json` | who the channel raided at the end, if it did |
| `summary.md` | the summary: stream info, overview, main topics, busiest moments, title/game timeline, subs/bits/raids and statistics |

Messages are written as they arrive, so the chat is kept even if the program is closed abruptly.

## Sharing it (Windows program)

To make the Windows program for people who don't have Python:

```powershell
winget install JRSoftware.InnoSetup   # once, for the installer
.\build.ps1
```

This creates in `dist\`:

- `TwitchStreamSummarySetup-<version>.exe`: an installer. It installs for the current user (no
  administrator rights), adds Start menu and desktop shortcuts, and can be uninstalled from
  Windows' Installed apps. Uninstalling keeps saved chats.
- `TwitchStreamSummary-<version>-windows.zip`: the same program to run without installing.

Python and everything else the program needs are packed into the .exe. It opens a window: they
sign in with Twitch, type a channel, it checks the channel is live, shows chat and the viewer
count as they arrive, and shows the summary when they click **Stop and summarize**. Sessions are
saved in `Documents\Twitch Stream Summary`; the sign-in is kept in
`%APPDATA%\TwitchStreamSummary` and removed on uninstall. The guide included for them is
[packaging/INSTALL.md](packaging/INSTALL.md). The program isn't signed, so Windows shows a
"Windows protected your PC" warning the first time (**More info > Run anyway**). The window is
also available from Python as `twitch-stream-summary-gui`.

### The Twitch app

Sign-in uses a Twitch app registered at [dev.twitch.tv/console](https://dev.twitch.tv/console)
with **Client Type: Public**. Public apps have no secret, so the app's Client ID is safe to
build into the program: set `CLIENT_ID` in `src/twitch_stream_summary/twitch_api.py`. The
`TWITCH_CLIENT_ID` environment variable overrides it.

Bump `__version__` in `src/twitch_stream_summary/__init__.py` before building a new release;
the installer then upgrades an existing install.

## Tests

```powershell
pytest
```
