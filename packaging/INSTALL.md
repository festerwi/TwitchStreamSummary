# Twitch Stream Summary

Watches a Twitch channel's chat, saves every message, and when you stop it writes a summary:
the main topics chat talked about, the busiest moments, top chatters, most used
words and emotes.
Chat bots and one-word messages are left out of the summary. You need a Twitch account to sign in.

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

1. The first time, click **Sign in with Twitch**. Your browser opens Twitch's own sign-in page;
   check the code matches the one in the program and approve it. The program never sees your
   password, and it can only read public stream information (whether a channel is live, its
   viewer count, title and game). It can't chat or change anything on your account. The
   sign-in lasts about a month; after that the program asks you to sign in again.
2. Type the Twitch channel you want to watch (for example `shroud`, or paste the channel's
   link) and click **Monitor**. You can do this before the stream starts:
   the program checks every 30 seconds whether it has gone live.
3. The program checks whether the channel is live. If it isn't, it asks whether to watch the
   chat anyway.
4. Chat appears in the window as it comes in (subs, gifts, cheers and raids are marked
   with `***`), and the viewer count updates every minute.
   It counts the channel you're watching only: when several streamers stream together,
   twitch.tv shows their combined "Total Viewers", which will be higher. Twitch also updates
   the count every few minutes, so it can lag a little behind the site.
5. When you're done, click **Stop and summarize**. The summary appears in the window.
   If the channel was live, watching also stops by itself when the streamer raids another
   channel, or when the stream has been offline for 3 minutes (a short drop doesn't count).

Sessions are saved in `Documents\Twitch Stream Summary\<channel>\<date and time>`. Click
**Open saved chats** to go there. Each session has:

- `chat.txt`: every chat message
- `summary.md`: the summary (open it with Notepad or any Markdown viewer)

If you close the window while watching, it asks whether to write the summary first.

## What the summary shows

- The stream's title and game, its peak and average viewers while you watched, and who the
  streamer raided at the end.
- **Title and game**: when the streamer changed the title or game (only shown if they did).
- **Subs, bits and raids**: new subs, resubs, gifted subs with the top gifters, bits with the
  top cheerers, channels that raided in, and announcements.
- **Overview** and **Main topics**: what several people in chat talked about, with real quotes.
- **Busiest moments**: when chat suddenly got much busier, and what it was saying.
- Top chatters, most used words and most used emotes.

The program writes the summary itself. It doesn't need an AI service, and it costs nothing.

To sign out, click **Sign out**. Uninstalling the program also removes the sign-in.

## Past broadcasts

Twitch doesn't let programs fetch old chat directly. Download a past broadcast's chat as JSON
with [TwitchDownloader](https://github.com/lay295/TwitchDownloader), then click
**Import past broadcast...** and choose the file.
