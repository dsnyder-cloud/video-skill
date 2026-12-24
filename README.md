# Video skill

A skill for AI assistants. It lets your AI download videos for you: you paste a link, or say
"download every video I have open in Chrome", and the files appear in your Downloads folder
as MP4s that play on any device.

**Sites:** YouTube, Reddit (videos, photos and photo slideshows), TikTok, Instagram,
X/Twitter (videos and photos) and more. It can also fetch YouTube
transcripts and subtitles.

Only download videos you have the right to keep, and follow each site's rules.

## What you need

- A **Mac with Apple silicon** (M1 or newer). Setup doesn't work on Intel Macs, Windows or Linux yet.
- An AI assistant that uses skills and can run commands on your Mac, such as:
  - **Claude Code** (in the Terminal, or the Code tab of the Claude desktop app)
  - **Codex** (OpenAI's coding assistant)
- About 1 GB of free space for the skill's own copy of its tools.
- **Google Chrome** (optional): needed only for videos that need you signed in, and for
  downloading every video open in Chrome tabs.

## Install (about 5 minutes)

1. **Download the skill.** On this page, click the green **Code** button, then **Download ZIP**.
   Open the ZIP, and move the `video-skill` folder somewhere it can stay, for example your
   Documents folder. (Don't leave it in Downloads if you clean that folder out.)
   If you know git, you can clone the repository instead.

2. **Open Terminal.** Press Command + Space, type `Terminal` and press Return.

3. **Run the installer.** Type `sh ` (with a space after it), drag the `install.sh` file
   from the `video-skill` folder into the Terminal window, and press Return.
   It downloads the tools the skill uses (ffmpeg, Node and yt-dlp) into the skill's own
   folder, and adds the skill to Claude Code and Codex. Nothing else on your Mac is changed.
   If your Mac asks to install the "command line developer tools", click **Install**, wait
   for it to finish, then run the installer again.

4. **Start a new chat** in your AI assistant.

## Use it

Just ask, in plain words:

- "Download https://www.youtube.com/watch?v=…"
- "Download every video I have open in Chrome."
- "Get the transcript of this YouTube video: …"
- "Download all the photos in this Reddit post: …"
- "Download just the audio of this video: …"
- "Subscribe to this YouTube channel: …" (see below)

In Claude Code you can also type `/video` followed by a link.

The first time the skill reads Chrome, your Mac may ask whether your AI app or Terminal may
control Chrome, or use your Chrome sign-in ("Chrome Safe Storage"). Click **OK** or **Allow**.
If sign-ins still don't work, give your AI app **Full Disk Access** in
System Settings › Privacy & Security.

## Follow YouTube channels

Like a YouTube subscription, without the website: you name a channel once, and its new videos
are downloaded into its own folder on your Mac by themselves.

- "Subscribe to this YouTube channel: https://www.youtube.com/@…"
- "Show me that channel's older videos" and then "download numbers 3 and 5 to 8"
- "Check that channel every 6 hours instead" or "put its videos in my Movies folder"
- "Name its files with the date first"
- "Which channels am I following?" and "stop following …"

The first time, your assistant asks a few questions and remembers the answers as your defaults:
the folder that holds one folder per channel, how files are named, how often to look for new
videos, the quality, and whether Shorts and live streams count. After that, "subscribe to this
channel" is all you need to say. Any channel can still have its own folder, file names,
interval and so on.

New videos are fetched by a small background job on your Mac (your assistant turns it on with
`./run --channels schedule on`). It runs while the Mac is awake and catches up after sleep.
Turn it off with `./run --channels schedule off`. If you follow many daily channels,
`./run --channels schedule on --staggered` spreads them across 24 groups, checking one
about every hour, without a burst after sleep or a long download. The other intervals
are unchanged. New daily channels join the smallest group, and removing one does
not reshuffle the others. `schedule on --no-staggered` restores ordinary interval checks.
Following a channel downloads nothing old unless you ask for it.

New subscription videos also get their original YouTube artwork as a hidden 960 × 540 JPEG
beside the finished file (e.g. `.video.mp4.jpg`), compatible with Tag and Cove. If YouTube
artwork is unavailable the download is still successful and Tag may generate a frame thumbnail.
To opt out, set `"youtube_thumbnails": false` inside `channels` in `settings.local.json`.
Optionally set `"after_download": ["/path/to/local-catalog-refresh"]` in the same
settings object. The command is run once per successful batch of new videos, after
conversion and sidecars, with `VIDEO_CHANNEL_FOLDER` set to that channel’s folder.
Failed or empty batches and audio-only downloads do not trigger it. A notification
failure never retries a video. For one generic notification after the whole check
or manual download batch (rather than per channel), set `"after_batch": ["/path/to/local-notification"]`
in the same local settings. It runs once only when at least one new video was
successfully saved, after catalog refreshes, and receives no title or filename
arguments. Audio-only, failed and empty batches never notify.

## Settings

The settings are in `settings.json` in the skill's folder:

| Setting | What it does | Default |
|---|---|---|
| `download_folder` | Where files are saved | `~/Downloads` (your Downloads folder) |
| `cookies_browser` | Browser whose sign-in is used when a site asks you to sign in (`chrome`, `safari`, `firefox`, `edge`, `brave` or `""` for never) | `chrome` |
| `h264` | Save videos as H.264 MP4, which plays everywhere (`true` or `false`) | `true` |

To change a setting just for yourself, make a file called `settings.local.json` next to it
with only the settings you want to change, for example:

```json
{"download_folder": "~/Movies/Downloads"}
```

Updates to the skill never overwrite `settings.local.json`, or `channels.local.json` (the
channels you follow). Your channel defaults are saved in `settings.local.json` under `channels`.

## Other AI assistants

Any assistant that can read files and run commands on your Mac can use the skill. After step 3,
tell it: "Read and follow the instructions in `<the video-skill folder>/skill/SKILL.md`, and run
its commands with `<the video-skill folder>/run`."

## Update or remove

- **Update:** download the new ZIP and replace the folder, keeping your `settings.local.json`
  and `channels.local.json`.
  Run `install.sh` again.
- **Remove:** if you follow channels, first run `./run --channels schedule off`. Then delete the `video-skill` folder, and the `video` folders in `~/.claude/skills`
  and `~/.codex/skills`.

## How it works (for the curious)

- `run` is the launcher. It uses the skill's own tools in `.runtime/`, reads the settings, and
  runs `skill/scripts/download_video.py` (or `chrome_tabs.py` for Chrome tabs, `channels.py`
  for followed channels).
  Try `./run --doctor` to see the tool versions.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) does the downloading. Reddit and X photos are
  saved by `skill/scripts/reddit_photos.py` and `x_photos.py`.
- Videos are kept as the site's own H.264 when it has one (usually 1080p). Otherwise they
  are converted with the Mac's hardware video encoder. When several files are downloaded,
  all downloads finish before any converting starts.
- Tests: `.runtime/env/bin/python3 -m unittest discover -s skill/tests`
- `claude-stub.md` is the maintainer's own pointer file; `install.sh` writes yours.

## Credits and licence

Based on the [youtube-downloader skill by daymade](https://github.com/daymade/claude-code-skills)
(MIT licence, see `LICENSE` and `UPSTREAM.txt`), extended with more sites, photos, Chrome
tabs, followed channels, H.264 output and automatic sign-in.
