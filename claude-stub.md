---
name: video
description: >-
  Download videos from YouTube, Reddit, RedGifs, TikTok, Instagram, X (Twitter), XNXX, Pornhub and xHamster, plus photos from Reddit (incl. slideshows) and X (also everything open in Chrome tabs), follow YouTube channels (subscribe: new videos download by themselves; pick older ones), fetch existing
  YouTube transcripts/subtitles or archive spoken video content as text, and download HLS streams (m3u8) with yt-dlp and ffmpeg.
  Use for Video skill health and subscription progress reports, local video NFO indexing, transcript/subtitle retrieval, text-first video archiving, video/audio downloads,
  protected streams with authentication headers, and download failures including nsig,
  403 or browser-cookie issues.
---

This is a discovery stub. Dave's own copy of the skill lives on the external drive (public repo dsnyder-cloud/video-skill; your own settings are in settings.local.json, never committed); nothing else is copied here.

1. Verify external storage: python3 -B "/Volumes/Storage/AI Projects/tools/storage/external_run.py" status. Require UUID 2A0927D0-1DF5-4A5D-BB9D-7899ABAB3ED1; if the drive is missing, stop and tell Dave.
2. Read and follow "/Volumes/Storage/AI Projects/projects/video-skill/skill/SKILL.md" and its references/ folder.
3. Use the project's own tools, never Homebrew or the home folder: the launcher "/Volumes/Storage/AI Projects/projects/video-skill/run".
   - Where the skill says `scripts/download_video.py ARGS`, run `run ARGS` (it adds the bundled Node runtime itself).
   - Where it says `yt-dlp`, `ffmpeg`, `ffprobe` or `node`, run `run --tool yt-dlp ...` and so on.
   - `run --chrome-tabs --list` / `run --chrome-tabs`: every YouTube video open in Chrome tabs (see "Download Every Video Open in Chrome" in SKILL.md).
   - `run --channels …`: follow YouTube channels (see "Follow YouTube Channels" in SKILL.md): `add`, `defaults`, `list`, `set`, `remove`, `check`, `videos`, `get`, `schedule`, `log`. The first `add` asks Dave for his defaults; ask him, never choose for him.
   - `run --doctor` shows the tool versions. If the runtime is missing, run bootstrap-mac.sh in that folder.
4. Dave's defaults (settings.json, 2026-12-16): files go to his default downloads folder (`download_folder` in settings.local.json, now ~/Library/CloudStorage/Dropbox/Downloads) unless he names another; his Chrome YouTube sign-in is used automatically when a download needs it (`cookies_browser`), without asking. Videos come out as H.264 + AAC MP4 so they play everywhere (`h264`). If his default downloads folder changes, update settings.json, commit and push.
5. Claude's command sandbox cannot read Chrome's profile folder (the Claude app itself has Full Disk Access since 2026-12-16). Run every Reddit download, every Chrome-tabs run with Reddit tabs, and any retry with the Chrome sign-in outside the sandbox; macOS may also ask Dave once to allow "Chrome Safe Storage" in Keychain. Never print cookie contents or counts.

For local video metadata, use the main skill's `./run --metadata` workflow; required aliases/state remain private.

When asked how Video is doing, use the main skill's live health-report workflow. Prefer the client's native in-chat visual dashboard; the PNG is an optional fallback or requested image. The graphic is guidance, not a fixed design.
