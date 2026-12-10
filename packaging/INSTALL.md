# Twitch Stream Summary

Watches a Twitch channel's chat, saves every message, and when you stop it writes a summary:
the main topics chat talked about, the busiest moments, chat votes, top chatters, most used
words and emotes.
Chat bots and one-word messages are left out of the summary. No Twitch account is needed.

## Install

1. Double-click **TwitchStreamSummarySetup.exe** and follow the steps. No administrator rights
   are needed, and nothing else has to be installed.
2. Start it from the Start menu or the desktop shortcut.

Windows may show "Windows protected your PC", because the program isn't signed by a known
publisher. Click **More info**, then **Run anyway**.

To remove it, use Windows Settings > Apps > Installed apps > Twitch Stream Summary > Uninstall.
Your saved chats in Documents stay.

If you got the .zip instead, unzip it anywhere and double-click **TwitchStreamSummary.exe**.

## Use

1. Type the Twitch channel you want to watch (for example `shroud`, or paste the channel's
   link) and click **Start watching**.
2. The program checks whether the channel is live. If it isn't, it asks whether to watch the
   chat anyway.
3. Chat appears in the window as it comes in.
4. When you're done, click **Stop and summarize**. The summary appears in the window.

Sessions are saved in `Documents\Twitch Stream Summary\<channel>\<date and time>`. Click
**Open saved chats** to go there. Each session has:

- `chat.txt`: every chat message
- `summary.md`: the summary (open it with Notepad or any Markdown viewer)

If you close the window while watching, it asks whether to write the summary first.

## What the summary shows

- **Overview** and **Main topics**: what several people in chat talked about, with real quotes.
- **Busiest moments**: when chat suddenly got much busier, and what it was saying.
- **Chat votes**: how chat answered yes/no questions.
- Top chatters, most used words and most used emotes.

The program writes the summary itself. It doesn't need an AI service, account or internet
connection for this, and it costs nothing.

## Past broadcasts

Twitch doesn't let programs fetch old chat directly. Download a past broadcast's chat as JSON
with [TwitchDownloader](https://github.com/lay295/TwitchDownloader), then click
**Import past broadcast...** and choose the file.
