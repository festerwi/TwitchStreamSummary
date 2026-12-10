# Twitch Stream Summary

Watches a Twitch channel's chat, saves every message, and when you stop it writes a summary:
the main ideas chat talked about, the overall mood, top chatters, most used words and emotes.
Chat bots and one-word messages are left out of the summary.

## Install

1. Unzip the folder anywhere, for example to your Documents.
2. Double-click **TwitchStreamSummary.exe**.

Windows may show "Windows protected your PC", because the program isn't signed by a known
publisher. Click **More info**, then **Run anyway**.

## Use

1. Type the Twitch channel you want to watch (for example `shroud`) and press Enter.
2. Chat appears in the window as it comes in.
3. When you're done, press **Ctrl+C**. The summary appears in the window.

Each session is saved next to the program in `chats\<channel>\<date and time>\`:

- `chat.txt`: every chat message
- `summary.md`: the summary (open it with Notepad or any Markdown viewer)

No Twitch account is needed.

## The written summary (optional)

The main ideas and mood are written by Claude, Anthropic's AI, which needs your own Anthropic
account. Without it you still get the statistics.

- If you use Anthropic's `ant` command-line tool, run `ant auth login` once.
- Otherwise, create an API key at https://platform.claude.com and save it by running this in
  PowerShell, then close and reopen the program:

  ```powershell
  setx ANTHROPIC_API_KEY "paste-your-key-here"
  ```

Claude usage is billed to your Anthropic account: a few cents for a quiet chat, more for a very
busy stream.

## More options

Open PowerShell in the program's folder (Shift + right-click the folder > Open in Terminal):

```powershell
.\TwitchStreamSummary.exe shroud                # skip the question
.\TwitchStreamSummary.exe shroud --minutes 30   # stop by itself after 30 minutes
.\TwitchStreamSummary.exe shroud --no-ai        # statistics only
.\TwitchStreamSummary.exe --help                # all options
```

## Past broadcasts

Twitch doesn't let programs fetch old chat directly. Download a past broadcast's chat with
[TwitchDownloader](https://github.com/lay295/TwitchDownloader) as JSON, then:

```powershell
.\TwitchStreamSummary.exe --import chat.json
```
