---
name: video
description: >-
  Download videos from YouTube, Reddit, RedGifs, TikTok, Instagram, X (Twitter), XNXX, Pornhub and xHamster, plus photos from Reddit (incl. slideshows) and X (also everything open in Chrome tabs), fetch existing
  YouTube transcripts/subtitles or archive spoken video content as text, and download HLS streams (m3u8) with yt-dlp and ffmpeg.
  Use for Video skill health and subscription progress reports, local video NFO metadata indexing, transcript/subtitle retrieval, text-first video archiving, video/audio downloads,
  protected streams with authentication headers, and download failures including nsig,
  403 or browser-cookie issues.
---

# Video (YouTube downloader)

Dave's `video` skill (renamed from youtube-downloader on 2026-12-16).

## Local video NFO indexing

Use `./run --metadata ROOT --dictionary PRIVATE_JSON --state PRIVATE_STATE` for
a metadata-only preview (add `--limit 25` for a sample). With permission, add
`--write` to create missing same-basename NFOs. Use `--mount MOUNT` for a mounted
share and `--after-run EXECUTABLE` for an authorized silent catalog refresh. Keep
aliases and precise per-file corrections in the ignored local dictionary; never
commit actual file names, metadata or private paths. Existing NFOs and original
videos are never overwritten. Explicit embedded metadata and approved aliases
take priority; do not invent missing identities, dates, or studios.

## Works With the Klipp Skill (Dave, 2026-12-16)

This skill only fetches. For editing what it downloaded (cutting sections, merging clips, collages, photo slideshows from downloaded Reddit photos, looping), use the separate **klipp** skill afterwards, giving it the exact file paths this skill printed (`File:` lines; with `--chrome-tabs`, every file in the run). The files are already H.264/AAC MP4, so they need no conversion before Klipp. Keep the two skills separate (Dave, 2026-12-16).

## Supported Sites (Dave, 2026-12-16)

- **YouTube** — everything below.
- **RedGifs** — `redgifs.com/watch/<id>` and `/ifr/<id>`; no sign-in needed. Best (HD) MP4 is taken; it is checked and converted to H.264 only if it is not already.
- **Reddit** — posts (`reddit.com/r/<sub>/comments/<id>/…`, `/user/<name>/comments/…`, share links `/r/<sub>/s/<code>`, `redd.it`, `v.redd.it`). Reddit refuses video without an account, so the launcher uses Dave's Chrome sign-in from the first attempt. Posts that link to RedGifs are followed to RedGifs by yt-dlp. Text/image posts have no video and are reported as failed.
- **TikTok** — `tiktok.com/@<user>/video/<id>`, `/embed/v2/<id>`, short links `vm.tiktok.com/…`, `vt.tiktok.com/…`, `tiktok.com/t/…`; no sign-in needed. TikTok's H.264 tops out at 720p (1080p is H.265 only), so by the H.264 rule the 720p H.264 is taken with no conversion. The watermarked "download" copy is never used. Photo posts have no video and are skipped. yt-dlp's curl_cffi helper is installed for TikTok.
- **Instagram** — reels and posts (`instagram.com/reel/<code>`, `/reels/<code>`, `/p/<code>`, `/tv/<code>`, also after `/<user>/`); public reels need no sign-in (run outside the sandbox so the Chrome sign-in can be used if Instagram asks). Older reels have 720p H.264; newer ones are often VP9 only and are converted (seconds). Profile grids (`/<user>/reels/`), stories and tags are skipped. Files are named by the caption's first line (up to 80 characters), because Instagram's own title is always "Video by <user>" (Dave, 2026-12-16); with no caption the title is kept.
- **X (Twitter)** — `x.com` / `twitter.com` posts (`/<user>/status/<id>`, `/i/status/<id>`, `.../video/1`); public posts need no sign-in (run outside the sandbox so the Chrome sign-in can be used for age-restricted or private posts). X's own H.264 is taken as delivered (stream + AAC audio, up to 1080p); its plain-MP4 copies are the same encode despite a higher listed bitrate. Files are named "Author - post text" (X cuts long text). **Photos** (Dave, 2026-12-16): `scripts/x_photos.py` reads the post through yt-dlp's own X reader and saves every photo at full size (`pbs.twimg.com/media/<id>.jpg?name=orig`), in the post's order, as `Author - text (1 of 4).jpg` (`Author - text.jpg` for one). A photo-only post ends there; a post with photos and a video saves the photos, then the video through yt-dlp.
- **XNXX** — `xnxx.com/video-<id>/<slug>` (listing pages such as Today's selection are skipped); no sign-in needed. Up to 1080p H.264 + AAC as delivered (the site doesn't label codecs; the after-download check confirms H.264).
- **Pornhub** — `pornhub.com/view_video.php?viewkey=<key>` (any language subdomain, .org/.net) and `/embed/<key>`; home, category and model pages are skipped; no sign-in needed. Up to 1080p H.264 + AAC as delivered. Streamed downloads can be a few seconds shorter than the listed length; that's normal.
- **xHamster** — `/videos/<slug>-<id>`, `/movies/<id>/<slug>.html`, `/xembed.php?video=<id>` on xhamster.com and its regional domains (xhamster.desi, .one, xhamster<N>.com …; the tab's own domain is kept); listing, category and creator pages are skipped; no sign-in needed. H.264 + AAC as delivered, up to 4K (2160x3840 seen).
- **Reddit photos** — a Reddit post that is a photo or a slideshow (gallery) is saved by `scripts/reddit_photos.py`, not yt-dlp: every photo at full size from i.redd.it, in the slideshow's order, as `Title (1 of 9).jpg` … (`Title.jpg` for one photo; `Title [postid] (1 of 9).jpg` if those names exist). Animated slideshow items are saved as MP4. Photos are never converted. Needs the Chrome sign-in (outside the sandbox). Reddit rate-limits bursts (429): the script waits and retries; if it still fails, wait a few minutes. Video and link posts go to yt-dlp as before. `/gallery/<id>` links work too.
- Same defaults on every site: the save folder from the settings (`download_folder`; ~/Downloads unless changed), H.264 + AAC MP4, title as file name ("Title [ID]" on a clash), several files downloaded before any conversion.
- Reading Chrome's sign-in: Dave gave the Claude app Full Disk Access (2026-12-16), so it works, but only outside Claude's command sandbox. Run Reddit downloads, and any Chrome-tabs run that includes Reddit, outside the sandbox. Inside it the error is "could not find chrome cookies database".
- RedGifs clips are often silent at the source; a video with no audio track is not a failure.

## Overview

Enable reliable video and audio downloads from YouTube and HLS streaming platforms (Mux, Vimeo, etc.) using yt-dlp and ffmpeg. This skill provides workflows for:
- YouTube downloads at available quality, with optional PO token and authorized cookie recovery
- HLS stream downloads with authentication headers
- Handling protected content and troubleshooting common download failures

## Goal Split: File vs. Text (Read First)

Before downloading anything, classify the request:

- **User wants the video/audio file itself** (save it, edit it, watch offline) → continue with the download flow below, unchanged.
- **User wants the spoken content as text** (transcript, subtitles, meeting notes, archive, "what was said") → follow `references/text-first.md` FIRST: existing archived transcripts → platform transcript APIs → yt-dlp subtitle-only → authorized audio track + ASR. Do not download the full video just to obtain text.

The text-first route never blocks a file request: when the user wants the file, download it with the unchanged flow below.

## Non-Technical User Experience (Default)

Assume the user is non-technical. Do not ask them to run commands. Execute everything yourself and report progress in plain language. Avoid mentioning tooling unless the user asks.

**Default flow:**
1. Ask for the URL (if not provided).
2. Fetch video metadata (title/uploader/duration/thumbnail) and confirm it matches the user's intent.
   - If yt-dlp is blocked by “confirm you’re not a bot”, fall back to YouTube oEmbed for title/uploader/thumbnail (duration may be unknown).
3. Offer simple choices (video vs. audio-only, quality, subtitles, save location).
4. Proceed with sensible defaults if the user does not specify:
   - Video download at best quality
   - With more than one file (Chrome tabs, playlists, several URLs), download all of them first and convert only after the last download finishes (Dave, 2026-12-16). Several URLs in one request: run each with `--no-convert`, then convert the files afterwards; `--playlist` already does this itself.
- MP4 merged output, H.264 video + AAC audio so it plays everywhere (Dave, 2026-12-16: the launcher passes `--h264` from settings.json; YouTube's own H.264 is always preferred, at its best resolution, even when a higher VP9/AV1 resolution exists: for most videos that means 1080p60 instead of 4K, with no conversion (Dave, 2026-12-16: converting 4K60 runs at only about real time). Conversion with the Mac's hardware encoder happens only when YouTube has no H.264 at all, or Dave gives an explicit --format)
   - Single video only (no playlists)
5. Download and report the final file path, file size, and resolution (if video).

**Offer choices in user-friendly terms:**
- “Download the video in best quality (default)”
- “Download audio only (MP3)”
- “Pick a quality: 1080p / 720p / 480p / 360p”
- “Include subtitles (if available)”
- “Save to your downloads folder (default: the folder in the settings, usually Downloads) or tell me another folder”

**Always render the thumbnail when available:**
- If metadata includes a thumbnail URL, include it using Markdown image syntax: `![Thumbnail](URL)`.

**Ask before doing extra work:**
- Confirm playlist downloads (can be large).
- Confirm installing/upgrading dependencies if missing.
- Dave's choice (2026-12-16): use his Chrome YouTube sign-in automatically when a download needs it (bot check, age-restricted, members-only, private, 403). No need to ask. The launcher retries with it by itself.
- If using cookies, never mention cookie counts or raw cookie details in user-facing responses. Say “used your Chrome login session”.
- Set up a PO Token helper only after an explicit token diagnostic or a user request, and within existing installation/service authorization. If that authorization is already present, execute the recovery and resume the download. Otherwise request only the missing permission. Do not install Docker as a fallback; use the authorized browser provider when appropriate.

**Legal/Safety reminder (brief):**
- Proceed only if the user has the rights or permission to download the content.

**Response template (use plain language, no commands):**
```
![Thumbnail](THUMBNAIL_URL)

Title: …
Channel: …
Duration: …

I can help you:
1) Download the video (best quality, MP4)
2) Download audio only (MP3)
3) Pick a specific quality (1080p/720p/480p/360p)
4) Include subtitles (if available)

Where should I save it? (Default: the folder in your settings, usually Downloads)
```

**If the user says “just download”:**
- Proceed with defaults and confirm when the download finishes.
  - If blocked, classify the actual diagnostic using the SOP below and execute the applicable authorized recovery.

## Download Every Video Open in Chrome (Dave, 2026-12-16)

When Dave asks to download the videos in his Chrome tabs ("download my open tabs", "all the videos in Chrome"):

1. Run `run --chrome-tabs --list` first. It reads every tab of every Chrome window with AppleScript and lists the videos it found on the supported sites (YouTube watch/shorts/live/youtu.be, Reddit posts and share links, RedGifs watch pages, TikTok videos and short links, Instagram reels and posts; front pages, playlists, channels and search pages are skipped; playlist, time and tracking parts are dropped; duplicates removed).
2. Then run `run --chrome-tabs` (plus any normal option such as `--quality 720p` or `--audio-only`). Each video is downloaded in turn with Dave's defaults. **All downloads finish before any conversion starts** (Dave, 2026-12-16); then the files that need it are converted to H.264. A summary with download and conversion times is printed at the end. Report that summary with each file's path.
3. Tabs are never closed or changed.
4. The first time, macOS asks Dave to allow controlling Google Chrome (System Settings > Privacy & Security > Automation). Claude's command sandbox may block AppleScript; if the tab read fails that way, run it outside the sandbox.

## Follow YouTube Channels (Dave, 2026-12-22)

A subscription without the YouTube website: a channel is set up once, and its new videos are then downloaded into its own folder by a background check. Everything goes through `run --channels COMMAND`. YouTube only.

**"Subscribe to this channel" / "follow this channel":**

1. Run `run --channels add "<channel link, @name, channel ID, or the link of one of its videos>"`.
2. **The first time only**, the command stops (exit code 4) and prints the questions about the defaults: parent folder (one folder per channel inside it), file names, how often to look, quality, whether Shorts and finished live streams count. Ask the person those questions in plain words, with the standard choice named for each. Save the answers with `run --channels defaults --parent "<folder>" --filename "<name>" --every <time> --quality <q> [--shorts] [--live]` (or `run --channels defaults --standard` if they want every standard choice), then run the `add` again. Never choose the defaults for them.
3. From then on `add` needs nothing more: the channel follows the defaults. Only when the person says this channel should differ, give the same options to `add` (or later to `set`): `--folder`, `--filename`, `--every`, `--quality`, `--shorts`/`--no-shorts`, `--live`/`--no-live`, `--audio`, plus `--name "<their own name for it>"`, `--match TEXT` / `--skip TEXT` (only / never titles with that text).
4. Setting a channel up downloads nothing old: what is on the channel that day counts as already there. If they also want its newest ones now, add `--latest N`.
5. If the output says the background check is off, run `run --channels schedule on` (see below) and say so.

**Options in words:**

- Folder: `--parent PATH` (defaults only) means one folder per channel inside PATH. `--folder` takes the whole pattern and may contain `{downloads}` (the skill's download folder) and `{channel}`; without `{channel}` every channel shares that one folder.
- File name, without the ending: `{title}`, `{channel}`, `{date}` (the upload date, 2026-12-22), `{date_long}` (Dec 22, 2026), `{id}`, e.g. `"{date} {title}"`. A yt-dlp template (`%(…)s`) also works. Two different videos that would get the same name: the second gets ` [ID]` at its end.
- Interval: `30m`, `2h`, `1d`, `1w`; 15 minutes at least.
- `run --channels set "<channel>" …` changes one channel; `--default FIELD` (folder, filename, every, quality, shorts, live, audio) gives that choice back to the defaults; `--pause` / `--resume`. `run --channels defaults …` changes the defaults later, and every channel without a choice of its own follows, also the ones already set up. Videos already downloaded are never moved or renamed.
- A channel is named by its name, part of it, or its @name.

**Other commands:**

- `run --channels list`: every channel with its folder, file name, interval, when it was last looked at, which choices are its own, and whether the background check is on.
- `run --channels check` looks at every channel now; `run --channels check "<channel>"` at one. New videos are downloaded oldest first. A premiere or a running live stream is taken once it is a finished video. Members-only videos are skipped. A download that fails is tried again at the next checks, with increasing delays (up to once daily after five tries), including earlier videos explicitly requested by ID even if they were part of the initial subscription baseline. A staggered background wake also retries a bounded group of failed IDs without checking all their channels for new uploads. With local `channels.stage_downloads` enabled, videos finish on the local runtime drive before verified publication to the destination. NAS failures retain the finished local file for the next retry rather than downloading it again.
- **Older videos:** `run --channels videos "<channel>"` lists the newest 30, numbered from the newest (`--limit N`, `--search TEXT`, `--since 2026-01-01`, `--until …`, `--all`, `--shorts`, `--live`); downloaded ones are marked. Then `run --channels get "<channel>" 3 5-8` downloads by those numbers; `get` also takes video IDs or links, `--latest N`, `--search TEXT`, `--since`/`--until`, `--all`; `--list` only shows what would be downloaded, `--again` downloads one a second time. Show the list and confirm before a large `get` (`--all`, a wide date range). The listed dates are YouTube's rough ones ("3 weeks ago"), so `--since`/`--until` are approximate for older videos; `{date}` in a file name is exact.
- `run --channels remove "<channel>"` stops following; the downloaded files stay.
- New subscription video downloads (including older videos fetched on request) save the original YouTube thumbnail as a hidden 960 × 540 JPEG beside the finished video: `.name.mp4.jpg` (including the video extension), using the best available source and falling back to Tag’s frame thumbnail if no usable image can be fetched. Artwork failure never fails or repeats a video download. Audio-only downloads do not get a thumbnail. Set `"youtube_thumbnails": false` under `channels` in settings.local.json to opt out. Existing videos are not re-downloaded or revisited.
- With `"release_nfo": true` under `channels` in settings.local.json, finished MP4 downloads get same-stem episode NFOs, including the creator’s YouTube description in `<plot>` when available. `run --channels sidecars [channel]` fills missing ones from download history. Existing NFOs stay untouched. The aired and premiered fields use the UTC YouTube publication date from the feed or watch page or, if unavailable, the trailing upload date from the standard dated filename. The datesource field distinguishes them. These dates describe the YouTube video. Other releases of a podcast may differ.
- `run --channels log` shows what the checks downloaded or could not.
- **Status / health / progress report:** When the person asks how Video is doing, get current factual data with `run --channels health-card`; its printed JSON contains the aggregate `report` object and an optional PNG path. This reads local saved state and receipts; it does not trigger downloads, change settings, or probe remote providers. Prefer the client’s native rich/in-chat visual (an interactive dashboard, cards or other supported visual components) rather than attaching an image by default. Use the client's capabilities and your own design judgment; the exact layout and style are not requirements. Useful elements are a timestamp, health indicator, active and paused subscriptions, recorded downloads and catalog/notification receipts in the last 24 hours, pending/repeated failures, scheduler state, daily-channel coverage, and latest recorded check. Use concise labels, large legible figures, progress bars only for measured completion, and clear success/warning/error colors; distinguish active work, waiting retries, old receipts and unknown values. When both Tag and Video are requested, show both sets of metrics. If native rich visuals are not available or a PNG is requested, use the optional image from `health-card` (`--output PATH.png` chooses its location), or give a concise plain-language report if visual delivery is not supported. If rendering fails, use the read-only `schedule status`, `failures --threshold 1 --json`, `list` and `log` commands for the facts you can corroborate; never invent missing figures. Keep personal channel names, file names, paths and raw errors out of the aggregate dashboard. Use the existing failure-details workflow for decisions.
- `run --channels failures` lists videos with at least three failed attempts (with the last recorded reason, title, exact ID and attempt count); `--json` is for a reporting assistant, `--threshold 1` includes the full queue. Show the person the failed titles/reasons and ask whether to skip. `run --channels skip-failed "CHANNEL" ID [ID ...]` previews; add `--confirm` only for the exact IDs the person chooses to skip. It stops automatic retries for those IDs without deleting files. Explicit `get` can try a skipped ID again if requested.

**The background check:** `run --channels schedule on` installs a small launchd agent on this Mac (`cloud.video-skill.channels`, in ~/Library/LaunchAgents). It wakes every 15 minutes while the Mac is awake and looks only at channels whose own interval has passed; after sleep it catches up. `schedule off` removes it (channels are kept), `schedule status` shows it. Its output is ~/Library/Logs/video-skill-channels.log. Downloads use the same defaults as single videos (H.264 + AAC MP4; with several new videos all downloads finish before any conversion). If a channel's videos need the browser sign-in, the background run may not be allowed to read it; then run `run --channels check` yourself outside the sandbox.

- For a large set of daily channels, use `run --channels schedule on --staggered`. This saves an hourly-stagger preference: spread daily subscriptions across 24 stable groups, check one about every hour while awake, and assign new daily channels to the smallest group. After sleep or a long download, resume with one group only; no catch-up stampede and no overlapping downloads. Other interval choices retain the ordinary 15-minute due checks. Manual checks and requested downloads are unchanged. `schedule on --no-staggered` restores ordinary checks; `schedule on` restores the previous choice. `schedule status` reports the installed mode and group sizes.
- Within each selected check batch, up to two read-only channel discovery tasks run ahead of the ordered download worker. A listing times out after 90 seconds; one failed listing does not prevent later channels from being checked. The single download lock and existing retry/group limits remain in place; downloads, NAS publication, conversion, sidecars and catalog notifications stay serial. Do not start extra scheduled groups or simultaneous downloads to speed up a check.
- Optional local catalog refresh: in `settings.local.json` under `channels`, set `"after_download": ["/absolute/path/to/local-command", "optional-argument"]`. The command runs once per batch that actually created a new video, after conversion, thumbnail and NFO work, with `VIDEO_CHANNEL_FOLDER` in its environment. No command for empty, failed or audio-only batches; hook errors do not fail a download or trigger redownloads. Keep the local command and personal routes out of the public repo.

- For one generic announcement across the entire scheduled check (including an hourly group) or requested `get`/`add --latest` batch, set `"after_batch": ["/absolute/path/to/local-notification"]` in the local channel settings. This is separate from per-channel catalog refreshes: no channel, title, or filename is passed, only one command invocation after the batch actually saves at least one new video. No invocation for empty, failed or audio-only batches. Notification errors never fail or retry a download; keep notification routes and credentials private.

The list of channels is personal: `channels.local.json` next to the settings, never committed. The defaults are saved under `"channels"` in `settings.local.json`.

## Reliable Download SOP (Internal)

Read [the download SOP](references/internal-sop.md) before retrying a failure. Start with the current yt-dlp default clients and the existing network configuration. Do not require a provider or switch to Android merely to begin a download; the first attempt runs without the browser sign-in, which is added automatically only if that attempt needs it.

## Agent Execution Checklist (Internal)

- Run `scripts/download_video.py URL --info` for metadata. It never starts a provider; its oEmbed fallback supplies limited fields when extraction fails.
- Render the thumbnail when available. Use the requested file/audio, quality, subtitles and save location; proceed with defaults when already specified or implied.
- Run the ordinary download first. With an installed Node runtime, pass `--js-runtimes node` when yt-dlp needs it; runtime installation still follows dependency authorization.
- After a local failure, use the [existing authorized downloader handoff](references/internal-sop.md#existing-authorized-downloader-handoff) when an available owner can complete the same file request; retain the local diagnostic and original archive destination.
- On failure, read the actual error and `-F` output. An absent requested format, images-only output, 403 or low resolution alone does not establish a token problem.
- If a failed request explicitly reports a missing/required PO Token, read [provider setup](references/po-token-setup.md). Within existing setup authorization, execute `--auto-po-token` and finish the original download; do not stop at giving the user a command. This option attempts the native route first, then permits a bounded provider retry and WPC recovery.
- Browser cookies are pre-authorized (Dave, 2026-12-16): the launcher passes `--auto-cookies chrome` from settings.json and retries once with the Chrome sign-in after a sign-in/bot/403 failure. Preserve that session and a compatible client throughout later retries.
- For an isolated 403/fragment failure, the wrapper can retry a quality preset once with progressive formats. Verify the resulting resolution; the fallback may be lower quality. Custom formats and audio-only requests keep their explicit selection.
- Verify the final file with `ffprobe` and report its path, size and actual resolution or audio properties. Provider health or a format listing alone is not a completed download.

## When to Use This Skill

This skill should be invoked when users:
- Request downloading YouTube videos or playlists
- Want to follow or subscribe to a YouTube channel, have its new videos downloaded automatically, or pick older videos from a channel (see "Follow YouTube Channels")
- Want to extract audio from YouTube videos
- Experience yt-dlp download failures or limited format availability
- Need help with format selection or quality options
- Report only low-quality (360p) formats available
- Ask about downloading YouTube content in specific quality (1080p, 4K, etc.)
- Need to convert downloaded WebM videos to MP4 format for wider compatibility
- Request downloading HLS streams (m3u8) from platforms like Mux, Vimeo, or other streaming services
- Need to download protected streams that require authentication headers

## Prerequisites

### 1. Verify yt-dlp Installation (Run this yourself)

```bash
which yt-dlp
yt-dlp --version
```

If missing or a current extraction diagnostic requires an update, obtain any missing install/upgrade authorization, then use the existing installation owner:

```bash
brew upgrade yt-dlp  # macOS
# or
pip install --upgrade yt-dlp  # Cross-platform
```

Check the current [EJS setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS) for the JavaScript runtime and challenge-solver requirements of the installed distribution. An installed Node binary may need explicit `--js-runtimes node`; do not treat an EJS/nsig failure as a PO Token failure.

### 2. Check Current Quality Access (Run this yourself)

Before downloading, check available formats:

```bash
yt-dlp -F "https://youtu.be/VIDEO_ID"
```

Compare the listed media streams with the requested quality. If only a low-resolution format appears, inspect extraction/runtime warnings and the source availability before choosing recovery.

## High-Quality Download Workflow

### Step 1: Try the Native Client Selection

Keep `player_client` unset unless there is a specific diagnostic or explicit request. The [official extractor guide](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#youtube) describes yt-dlp's default attempt with clients that do not require tokens. Available formats depend on the video, account, client, network and current YouTube enforcement.

### Step 2: Download and Escalate Only When Needed

```bash
# Download best quality up to 1080p
scripts/download_video.py "VIDEO_URL" --quality 1080p

# Download best available quality
scripts/download_video.py "VIDEO_URL"

# After an explicit token requirement, with setup already authorized
scripts/download_video.py "VIDEO_URL" --auto-po-token
```

For installation and provider-specific recovery, load [PO Token setup](references/po-token-setup.md). Do not infer a provider requirement from resolution alone.

### Step 3: Verify Download Quality

```bash
# Check video resolution
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,codec_name -of default=noprint_wrappers=1 video.mp4
```

Expected output for 1080p:
```
codec_name=vp9
width=1920
height=1080
```

## Authorized Browser Cookies Method

Use cookies when the content requires the account or a bot check persists. Dave has pre-authorized his Chrome sign-in, so no permission request is needed. Cookies authenticate a session; they do not replace a missing PO Token:

```bash
# Firefox
yt-dlp --cookies-from-browser firefox -f "bestvideo[height<=1080]+bestaudio/best" "VIDEO_URL"

# Chrome
yt-dlp --cookies-from-browser chrome -f "bestvideo[height<=1080]+bestaudio/best" "VIDEO_URL"
```

**Benefits**: Access to age-restricted and members-only content.
**Requirements**:
- Must be logged into YouTube in the specified browser.
- Browser and yt-dlp must use the same IP/proxy.
- Preserve yt-dlp's default cookie-compatible clients; use `web_safari` only as a targeted retry. Do not combine account cookies with Android/iOS clients that do not support them.

## Common Tasks

### Audio-Only Download (Run this yourself)

Extract audio as MP3:

```bash
yt-dlp -x --audio-format mp3 "VIDEO_URL"
```

### Custom Output Directory (Run this yourself)

```bash
yt-dlp -P ~/Downloads/YouTube "VIDEO_URL"
```

### Download with Subtitles (Run this yourself)

```bash
yt-dlp --write-subs --sub-lang en "VIDEO_URL"
```

### Playlist Download (Run this yourself)

```bash
yt-dlp -f "bestvideo[height<=1080]+bestaudio/best" "PLAYLIST_URL"
```

### Convert WebM to MP4 (Run this yourself)

YouTube high-quality downloads often use WebM format (VP9 codec). Convert to MP4 for wider compatibility:

```bash
# Check if ffmpeg is installed
which ffmpeg || brew install ffmpeg  # macOS

# Convert WebM to MP4 with good quality settings
ffmpeg -i "video.webm" -c:v libx264 -preset medium -crf 23 -c:a aac -b:a 128k "video.mp4"
```

**Parameters explained:**
- `-c:v libx264`: Use H.264 video codec (widely compatible)
- `-preset medium`: Balance between encoding speed and file size
- `-crf 23`: Constant Rate Factor for quality (18-28 range, lower = better quality)
- `-c:a aac`: Use AAC audio codec
- `-b:a 128k`: Audio bitrate 128 kbps

**Tip**: Conversion maintains 1080p resolution and provides ~6x encoding speed on modern hardware.

## Troubleshooting Quick Reference

### Missing Quality / Only Images / Requested Format Not Available

Inspect `-F`, the selected format expression, current yt-dlp/EJS/runtime warnings and source availability. These messages have multiple causes. Enter provider setup only when a failed extraction or media request also names a missing/required PO Token. Do not install a provider because a requested height or format ID is absent.

### Sign in to Confirm You’re Not a Bot

Check that the intended proxy/network is in use. If the challenge persists, the launcher retries with Dave's Chrome sign-in automatically (pre-authorized); retain that session for further retries.

### nsig / JavaScript Challenge Failure

Check the installed yt-dlp version and the [EJS runtime and solver instructions](https://github.com/yt-dlp/yt-dlp/wiki/EJS). Repair the diagnosed prerequisite within authorization. Android or AndroidVR can be selected explicitly for a bounded diagnostic, but neither is the default recovery or a guaranteed solution.

### 403 / SSL EOF / Fragment Errors

Distinguish a media 403 from TLS, timeout, proxy and provider-health errors. A generic 403 does not prove a Token requirement. Check the network path first for SSL/timeout failures; retry only after a relevant change. The wrapper's single progressive retry applies to 403/fragment failures with quality presets, and may reduce quality.

### Slow Downloads or Network Errors

For users in China or behind restrictive proxies:
- Downloads may be slow due to network conditions
- Allow sufficient time for completion
- yt-dlp automatically retries on transient failures

### PO Token Warning (Harmless)

```
WARNING: android client https formats require a GVS PO Token
```

**Action**: A successful, verified download needs no repair for an unused-client warning. On failure, read the full diagnostic and actual formats before choosing a token branch.

## Bundled Script Reference

### scripts/download_video.py

Use this wrapper for native-client downloads and bounded diagnostic recovery. It does not install/start providers by default. Run through the launcher it reads Chrome cookies only after a failure that needs a sign-in (`--auto-cookies`). Execute it yourself and report the verified file.

**Basic usage:**
```bash
scripts/download_video.py "VIDEO_URL"
```

**Arguments:**
- `url` - YouTube video URL (required)
- `-o, --output-dir` - Output directory
- `--output-template` - Output filename template (yt-dlp syntax)
- `-f, --format` - Format specification
- `-q, --quality` - Quality preset (best, 1080p, 720p, 480p, 360p, worst). Default: best (skipped for `--audio-only`)
- `-a, --audio-only` - Extract audio as MP3
- `--subtitles` - Download subtitles if available
- `--sub-lang` - Subtitle languages (comma-separated, default: en)
- `--cookies-from-browser` - Load cookies from a browser (e.g., chrome, firefox)
- `--cookies-file` - Load cookies from a cookies.txt file
- `--h264` - H.264/AAC MP4: prefer YouTube's H.264 at the best resolution, else convert after download (launcher default from settings.json)
- `--auto-cookies` - Browser whose sign-in is used automatically after a sign-in/bot/403 failure (the launcher passes chrome from settings.json)
- `--player-client` - Use a specific YouTube player client (e.g., web_safari)
- `--auto-po-token` - Authorize provider setup after a failed explicit missing/required-token diagnostic; try native clients first, then Docker bgutil or browser WPC
- `--no-auto-po-token` - Disable provider setup (default); does not disable already-installed yt-dlp plugins
- `--proxy` - Proxy URL for yt-dlp and the PO Token provider (e.g., http://127.0.0.1:1082)
- `--wpc-browser-path` - Browser executable path for WPC provider
- `-F, --list-formats` - List available formats
- `--merge-format` - Merge output container (e.g., mp4, mkv). Default: mp4
- `--playlist` - Allow playlist downloads (default: single video only)
- `--info` - Print title/uploader/duration/thumbnail and exit
- `--no-android-client` - Retained compatibility option; the wrapper already leaves native client selection unchanged
- `--js-runtimes` - Pass an installed runtime to yt-dlp, e.g. `node` or `node:/path/to/node`

## Quality Expectations

Do not promise a resolution based on a provider/client/cookie combination. Request the desired quality, inspect available formats, and verify the actual downloaded file. A successful high-resolution download without new provider setup proves only that input and environment; installed plugins or configuration may still contribute. A provider cannot create a resolution absent from the source.

## HLS Stream Downloads (m3u8)

For streaming platforms like Mux, Vimeo, and other HLS-based services, use ffmpeg as the primary tool. These streams often require authentication headers that yt-dlp may not handle correctly.

### Identifying HLS Streams

HLS streams use `.m3u8` playlist files:
- Master playlist: Lists multiple quality options
- Rendition playlist: Contains actual video/audio segment URLs

### Download Workflow

#### Step 1: Obtain the Stream URL

Get the m3u8 URL from the video source. For protected streams:
1. Open browser DevTools → Network tab
2. Play the video
3. Filter for "m3u8" to find the playlist URLs
4. Copy the rendition URL (usually contains quality info like "rendition.m3u8")

#### Step 2: Identify Required Headers

Many CDNs require authentication headers:
- **Referer**: Origin website (e.g., `https://maven.com/`)
- **Origin**: Same as Referer for CORS
- **User-Agent**: Browser identification

Check the Network tab to see which headers the browser sends.

#### Step 3: Download with ffmpeg

Use ffmpeg with the `-headers` flag for protected streams:

```bash
ffmpeg -headers "Referer: https://example.com/" \
  -protocol_whitelist file,http,https,tcp,tls,crypto,httpproxy \
  -i "https://cdn.example.com/path/rendition.m3u8?params" \
  -c copy -bsf:a aac_adtstoasc \
  output.mp4
```

**Key parameters:**
- `-headers`: Set HTTP headers (critical for authentication)
- `-protocol_whitelist`: Enable required protocols for HLS
- `-c copy`: Stream copy (no re-encoding, faster)
- `-bsf:a aac_adtstoasc`: Fix AAC audio compatibility

**Common header patterns:**
```bash
# Single header
-headers "Referer: https://example.com/"

# Multiple headers
-headers "Referer: https://example.com/" \
-headers "User-Agent: Mozilla/5.0..."

# Alternative syntax
-headers $'Referer: https://example.com/\r\nUser-Agent: Mozilla/5.0...'
```

### Handling Separate Audio/Video Streams

Some platforms (like Mux) deliver audio and video separately:

1. **Download audio stream:**
```bash
ffmpeg -headers "Referer: https://example.com/" \
  -protocol_whitelist file,http,https,tcp,tls,crypto,httpproxy \
  -i "https://cdn.example.com/audio/rendition.m3u8" \
  -c copy audio.m4a
```

2. **Download video stream:**
```bash
ffmpeg -headers "Referer: https://example.com/" \
  -protocol_whitelist file,http,https,tcp,tls,crypto,httpproxy \
  -i "https://cdn.example.com/video/rendition.m3u8" \
  -c copy video.mp4
```

3. **Merge streams:**
```bash
ffmpeg -i video.mp4 -i audio.m4a -c copy merged.mp4
```

### Troubleshooting HLS Downloads

#### 403 Forbidden Errors

**Cause**: Missing or incorrect authentication headers.

**Solution**:
1. Verify Referer header matches the video source website
2. Check if additional headers (Origin, User-Agent) are needed
3. Ensure the m3u8 URL includes all query parameters from browser

#### yt-dlp Stuck on Cookie Extraction

**Symptom**: `Extracting cookies from chrome` hangs indefinitely.

**Solution**: Use ffmpeg directly instead of yt-dlp for HLS streams.

#### Protocol Not Whitelisted

**Error**: `Protocol 'https' not on whitelist 'file,crypto,data'`

**Solution**: Add `-protocol_whitelist file,http,https,tcp,tls,crypto,httpproxy`

#### Empty Segments or No Streams

**Cause**: Expired signatures in the m3u8 URLs.

**Solution**:
1. Get fresh URLs from browser DevTools
2. Download immediately after obtaining URLs
3. Look for rendition URLs with updated signature parameters

### Performance Tips

- HLS downloads typically run at 10-15x realtime speed
- No re-encoding with `-c copy` (fastest)
- Monitor download with real-time progress display
- Use absolute output paths to avoid directory confusion

## Further Reading

- **PO Token Setup**: See `references/po-token-setup.md` for detailed installation and troubleshooting
- **Internal SOP**: `references/internal-sop.md` — the short list of yt-dlp failures that look like something else (URLs unquoted in zsh, proxy not reaching the PO Token provider). Read it first when a download fails for no obvious reason
- **yt-dlp Documentation**: https://github.com/yt-dlp/yt-dlp
- **Format Selection Guide**: https://github.com/yt-dlp/yt-dlp#format-selection

## Next Step: Text From the Video

Two situations, two routes:

- **The user's goal is text and nothing has been downloaded yet**: do not download the video just to get text — follow the text-first ladder in `references/text-first.md` (existing archived transcripts → platform transcript APIs → yt-dlp subtitle-only → authorized audio track + ASR).
- **The user already has the downloaded file and now also wants text**: still check existing transcripts and original subtitles using its known source identity. If those checks yield no usable text, reuse the local file at level L4 without another download. Proactively suggest:

```
Download complete: [filename]

If you need the spoken content as text, I can transcribe it for you.

Options:
A) Transcribe with /daymade-audio:asr-transcribe-to-text (Recommended for speech-to-text)
B) No thanks — I just needed the video file
```
