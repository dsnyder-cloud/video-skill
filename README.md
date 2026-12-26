# Video skill

A skill for AI assistants. It lets your AI download videos for you: you paste a link, or say
"download every video I have open in Chrome", and the files appear in your Downloads folder
as broadly compatible MP4s. You can also follow YouTube channels so their new uploads
appear automatically, with their thumbnails and optional media-library metadata.

**Sites:** YouTube, Reddit (videos, photos and photo slideshows), TikTok, Instagram,
X/Twitter (videos and photos), RedGifs and other supported video sites. It can also fetch
YouTube transcripts and subtitles without downloading the whole video, save audio-only MP3s,
and handle authorized HLS stream links. Site access and available quality can vary.

Only download videos you have the right to keep, and follow each site's rules.

## Index local video metadata

Use the local-only scanner to create standard NFO sidecars beside existing videos.
It reads container tags and technical properties, recognizes names using a private
alias dictionary and explicit filename lists, and leaves uncertain fields blank.
It never renames, re-encodes, or overwrites videos or an existing NFO. It does not
send filenames or footage to a metadata service.

```sh
./run --metadata /path/to/videos --dictionary .runtime/metadata-dictionary.json --state .runtime/metadata-state.json --limit 25
./run --metadata /path/to/videos --dictionary .runtime/metadata-dictionary.json --state .runtime/metadata-state.json --write
```

The first command previews counts only; omit `--limit` for the entire folder.
An optional locally managed dictionary has `studios` and `actors` mappings from
normalized aliases to display names, plus per-file `overrides` guarded by file
size and modification time. Keep it and the progress/failure state private.
Use `--mount` to require a mounted media volume. An operating-system scheduler
may invoke the same command periodically; settled files with existing NFOs are
skipped and transient failures retried with backoff.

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
control Chrome, or use your Chrome sign-in ("Chrome Safe Storage"). Approve only if you want
the skill to have that access. If background sign-ins fail, run the download/check manually with
the necessary browser permissions. Restricted content still requires your own authorized access.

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
interval and so on. Choose optional Shorts, finished live streams, audio-only downloads,
and title filters. A paused channel keeps its history; resuming it continues following.
Unfollowing never deletes downloaded files.

New videos are fetched by a small background job on your Mac (your assistant turns it on with
`./run --channels schedule on`). The ordinary scheduler wakes every 15 minutes while the Mac is
awake and checks channels whose chosen interval has passed.
Turn it off with `./run --channels schedule off`. If you follow many daily channels,
`./run --channels schedule on --staggered` spreads them across 24 groups, checking one
about every hour, without a burst after sleep or a long download. The other intervals
are unchanged. New daily channels join the smallest group, and removing one does
not reshuffle the others. `schedule on --no-staggered` restores ordinary interval checks.
Within the selected group, at most two read-only channel listings are prefetched while
the downloader works. Downloads, conversions, publication to network storage, sidecars
and catalog refreshes still run one at a time, in channel order. A stalled listing times
out and the next channel can proceed; retries retain their existing limits. The scheduler
does not reserve extra groups or run overlapping download batches.
Following a channel normally starts with future uploads. Ask for older downloads explicitly;
the initial recent uploads are marked as already seen so subscribing does not fetch the archive.

### Examples for a channel

You can ask your assistant to do all of this in plain language, or use the command line:

```sh
# Choose defaults the first time (one folder per channel)
./run --channels defaults --parent "$HOME/Movies/Videos" --filename "{date} {title}" --every 1d --quality 1080p --shorts

./run --channels add "@ExampleChannel" --latest 3
./run --channels schedule on --staggered
./run --channels schedule status
./run --channels list
./run --channels check "@ExampleChannel"
./run --channels videos "@ExampleChannel" --shorts
./run --channels get "@ExampleChannel" 3 5-8 --shorts
./run --channels get "@ExampleChannel" --shorts --all --list
./run --channels log
./run --channels health-card # local PNG report of live saved state and recent activity
```

Use `{channel} - {title} - {date_long}` for names such as `Channel - Episode Title - Dec 25, 2026.mp4`; `{date}` retains YYYY-MM-DD.


The final `get --list` example previews the selection without downloading; confirm a large
batch before fetching it. Remove `--list` after the selection is approved. You can select
older videos by number, ID, link, latest count, title search or date range; the listed dates
for older videos may be approximate, but upload dates in filenames come from the video.
Completed downloads are skipped by default. `--again` allows an intentional repeat.

### Visual health report

Ask your assistant how Video is doing for a visual dashboard in the chat. Clients with
native rich visuals can present cards, indicators and progress bars in their own style.
The assistant uses actual saved state: active/paused subscriptions, last-24-hour recorded
downloads, retry counts, scheduler status, completed daily channel checks, and recent
catalog/notification receipts. The layout is flexible; missing measurements stay unknown.

`./run --channels health-card` prints a structured aggregate JSON report and creates an
optional PNG (use `--output PATH.png` to choose a location). The PNG can be used in clients
without native visuals or when an image is wanted. A concise text report is also suitable
where graphics cannot be shown. The report contains aggregate metrics only, not private
titles or file paths. It reads local saved state and does not start downloads, run network
checks, or change settings. PNG rendering uses the bundled FFmpeg build with SVG support.

### Thumbnails, release dates and media libraries

New subscription videos also get their original YouTube artwork as a hidden 960 × 540 JPEG
beside the finished file (e.g. `.video.mp4.jpg`), compatible with Tag and Cove Player.
If YouTube artwork is unavailable, the download is still successful and Tag may generate a
frame thumbnail. Artwork failures do not cause another download. Audio-only downloads do not
get a thumbnail. Set `"youtube_thumbnails": false` inside `channels` in `settings.local.json`
to opt out.

With `"release_nfo": true` in the same settings object, finished MP4 downloads also receive
a same-stem episode NFO (for example, `video.nfo`) with the title, channel, release date and source video description (as the standard `<plot>` field, when available).
The date is YouTube's UTC publication date from the feed or watch page, or the upload date
at the end of a dated filename when publication metadata is unavailable. This can differ
from a local calendar date or the date a podcast first aired elsewhere.
`./run --channels sidecars` (or add a channel name) fills missing NFOs from download history,
without downloading the videos again or overwriting existing NFOs.

### Reliable downloads and network storage

A failed channel download stays in the retry queue, including a requested older video.
Scheduled retries back off from 15 minutes to longer delays, eventually retrying at most once
a day after five failed attempts. With the staggered scheduler, up to three eligible failed
videos outside the scheduled channel group can also be retried per wake without rechecking
all their channels. Completed downloads are not repeated.

After three failed attempts, the failure report includes each pending video's channel, title,
exact video ID, attempt count and latest classified reason. This lets an assistant show the
problem and ask which videos to keep retrying or skip. The skill provides the report; an
assistant or separate monitoring integration can surface it to you.

```sh
./run --channels failures              # three or more failed attempts
./run --channels failures --threshold 1 # all pending failures
./run --channels failures --json       # machine-readable report

# Preview which exact pending video would stop retrying:
./run --channels skip-failed "@ExampleChannel" VIDEO_ID
# Only after you approve that exact selection:
./run --channels skip-failed "@ExampleChannel" VIDEO_ID --confirm
```

Skipping stops automatic retries for the selected IDs; it does not delete existing files.
An explicitly requested `get` can try a skipped ID again.

If you save subscription videos to a NAS or other mounted storage, enable
`"stage_downloads": true` in `channels` in `settings.local.json`. Videos finish locally
on the skill's runtime drive, then are copied to the destination and checked using file size
and a SHA-256 readback before publication, without overwriting existing files. If a network
write fails, the verified completed local copy is retained for the next retry rather than
fetched again. Keep enough local storage for the largest download and any pending copies;
`"stage_min_free_bytes"` optionally specifies a free-space threshold checked before beginning
a fresh staged download. Once publication succeeds and the result is recorded, the
successfully staged copy is cleaned up.

### Optional integrations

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

Your local settings and subscription history live in `settings.local.json` and
`channels.local.json`. Preserve both when updating. Your channel defaults are saved in
`settings.local.json` under `channels`, and optional integrations can live in that same object:

```json
{
  "channels": {
    "youtube_thumbnails": true,
    "release_nfo": true,
    "stage_downloads": true,
    "stage_min_free_bytes": 10737418240
  }
}
```

Merge these choices into your existing local settings; do not discard channel defaults.
These are example optional settings (the release NFO and staging options are off until
enabled). The free-space value is 10 GiB, not a quota. Keep your local settings, history,
notification routes and account data private.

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
  are converted with the Mac's hardware video encoder. With ordinary multi-file downloads, all downloads finish before conversion starts;
  optional staged subscription downloads instead finish and verify each file before publication.
- Tests: `.runtime/env/bin/python3 -m unittest discover -s skill/tests`
- `claude-stub.md` is the maintainer's own pointer file; `install.sh` writes yours.

## Credits and licence

Based on the [youtube-downloader skill by daymade](https://github.com/daymade/claude-code-skills)
(MIT licence, see `LICENSE` and `UPSTREAM.txt`), extended with more sites, photos, Chrome
tabs, followed channels, H.264 output, authorized sign-in, thumbnails, metadata,
verified publication, and retry management.
