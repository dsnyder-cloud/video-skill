#!/usr/bin/env python3
"""
Download every video open in Google Chrome tabs (Dave, 2026-12-16).

Reads the address of every tab in every Chrome window with AppleScript, keeps
single-video links from the supported sites (YouTube: watch, shorts, live,
youtu.be; Reddit posts and redd.it links; RedGifs watch pages; TikTok videos
and short links; Instagram reels and posts; X/Twitter posts; XNXX, Pornhub and xHamster videos), drops
playlist/time/tracking parameters and duplicates, then runs download_video.py
once per video with the same options. Tabs are never closed or changed.

Usage (through the launcher, which adds Dave's defaults):
    run --chrome-tabs              download them all
    run --chrome-tabs --list       only show what would be downloaded
    run --chrome-tabs --quality 720p   any download_video.py option is passed on
"""

import importlib.util
import os
import re
import subprocess
import tempfile
import sys
import time
from pathlib import Path
from typing import Iterable, List, Optional
from urllib.parse import parse_qs, urlparse

APPLESCRIPT = '''
if application "Google Chrome" is not running then return ""
set out to ""
tell application "Google Chrome"
    repeat with w in windows
        repeat with t in tabs of w
            set out to out & (URL of t) & linefeed
        end repeat
    end repeat
end tell
return out
'''

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
REDDIT_HOST = re.compile(r"^(?:[a-z0-9-]+\.)?reddit\.com$")
REDDIT_ID = re.compile(r"^[a-z0-9]{4,10}$")
REDGIFS_HOSTS = {"redgifs.com", "www.redgifs.com", "v3.redgifs.com"}
REDGIFS_ID = re.compile(r"^[a-z]+$")
TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
PORNHUB_HOST = re.compile(r"^(?:[a-z0-9-]+\.)?pornhub(?:premium)?\.(?:com|net|org)$")
PORNHUB_KEY = re.compile(r"^[0-9a-z]+$", re.I)
XHAMSTER_HOST = re.compile(
    r"^(?:[a-z0-9-]+\.)?(?:xhamster\.(?:com|one|desi)|xhms\.pro|xhamster\d+\.(?:com|desi)|xhday\.com|xhvid\.com)$")
XHAMSTER_VIDEO = re.compile(r"^.*-([0-9A-Za-z]+)$")
XNXX_HOSTS = {"xnxx.com", "www.xnxx.com", "video.xnxx.com", "xnxx3.com", "www.xnxx3.com"}
XNXX_VIDEO = re.compile(r"^video-?([0-9a-z]+)$")
X_HOSTS = {"x.com", "www.x.com", "mobile.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
INSTAGRAM_CODE = re.compile(r"^[A-Za-z0-9_-]{5,}$")


def chrome_tab_urls() -> List[str]:
    result = subprocess.run(["osascript", "-e", APPLESCRIPT], capture_output=True, text=True)
    if result.returncode != 0:
        message = result.stderr.strip()
        if "-1743" in message or "not allowed" in message.lower():
            raise RuntimeError(
                "macOS has not allowed controlling Chrome yet. Allow it in System Settings > "
                "Privacy & Security > Automation (Google Chrome), then try again.")
        raise RuntimeError(f"Could not read Chrome's tabs: {message or 'osascript failed'}")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def video_id(url: str) -> Optional[str]:
    """The YouTube video ID of a tab address, or None if it is not a single video."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    parts = [part for part in parsed.path.split("/") if part]
    candidate = None
    if host == "youtu.be" and parts:
        candidate = parts[0]
    elif host in YOUTUBE_HOSTS:
        if parsed.path == "/watch":
            candidate = (parse_qs(parsed.query).get("v") or [None])[0]
        elif len(parts) >= 2 and parts[0] in {"shorts", "live", "embed"}:
            candidate = parts[1]
    return candidate if candidate and VIDEO_ID.match(candidate) else None


def video_link(url: str) -> Optional[tuple]:
    """(site, id, clean link) for a single video on a supported site, else None."""
    vid = video_id(url)
    if vid:
        return ("youtube", vid, f"https://www.youtube.com/watch?v={vid}")
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    parts = [part for part in parsed.path.split("/") if part]
    if REDDIT_HOST.match(host):
        # /gallery/<id> (a slideshow link)
        if len(parts) == 2 and parts[0] == "gallery" and REDDIT_ID.match(parts[1].lower()):
            return ("reddit", parts[1].lower(), f"https://www.reddit.com/comments/{parts[1].lower()}/")
        # /r/<sub>/comments/<id>/<slug>/ , /user/<name>/comments/<id>/ , /comments/<id>/
        if "comments" in parts:
            index = parts.index("comments")
            if index + 1 < len(parts) and REDDIT_ID.match(parts[index + 1].lower()):
                post = parts[index + 1].lower()
                prefix = "/".join(parts[:index])
                return ("reddit", post, f"https://www.reddit.com/{prefix + '/' if prefix else ''}comments/{post}/")
        # Share links (/r/<sub>/s/<code>) redirect to the post; yt-dlp follows them.
        if len(parts) == 4 and parts[0] == "r" and parts[2] == "s":
            return ("reddit-share", parts[3], f"https://www.reddit.com/{'/'.join(parts)}")
        return None
    if host in {"redd.it", "v.redd.it"} and len(parts) == 1 and REDDIT_ID.match(parts[0].lower()):
        return (host, parts[0].lower(), f"https://{host}/{parts[0]}")
    if host in TIKTOK_HOSTS:
        # /@<user>/video/<id> , /embed/v2/<id> , /t/<code> (short link, followed by yt-dlp)
        if len(parts) >= 3 and parts[0].startswith("@") and parts[1] == "video" and parts[2].isdigit():
            return ("tiktok", parts[2], f"https://www.tiktok.com/{parts[0]}/video/{parts[2]}")
        if len(parts) >= 2 and parts[0] == "embed" and parts[-1].isdigit():
            return ("tiktok", parts[-1], f"https://www.tiktok.com/embed/v2/{parts[-1]}")
        if len(parts) == 2 and parts[0] == "t":
            return ("tiktok-short", parts[1], f"https://www.tiktok.com/t/{parts[1]}")
        return None
    if PORNHUB_HOST.match(host):
        # /view_video.php?viewkey=<key> , /embed/<key> ; other pages (home, categories, models) are skipped
        key = None
        if parts == ["view_video.php"]:
            key = (parse_qs(parsed.query).get("viewkey") or [""])[0]
        elif len(parts) == 2 and parts[0] == "embed":
            key = parts[1]
        if key and PORNHUB_KEY.match(key):
            return ("pornhub", key, f"https://www.pornhub.com/view_video.php?viewkey={key}")
        return None
    if XHAMSTER_HOST.match(host):
        # /videos/<slug>-<id> , /movies/<id>/<slug>.html , /xembed.php?video=<id> ; same host kept (regional domains)
        if len(parts) == 2 and parts[0] == "videos":
            found = XHAMSTER_VIDEO.match(parts[1])
            if found:
                return ("xhamster", found.group(1), f"https://{host}/videos/{parts[1]}")
        if len(parts) == 3 and parts[0] == "movies" and parts[2].endswith(".html"):
            return ("xhamster", parts[1], f"https://{host}/movies/{parts[1]}/{parts[2]}")
        if parts == ["xembed.php"]:
            vid = (parse_qs(parsed.query).get("video") or [""])[0]
            if vid.isdigit():
                return ("xhamster", vid, f"https://{host}/xembed.php?video={vid}")
        return None
    if host in XNXX_HOSTS:
        # /video-<id>/<slug> ; listing pages (/todays-selection, /search/...) are skipped
        found = XNXX_VIDEO.match(parts[0]) if parts else None
        if found:
            slug = f"{parts[1]}" if len(parts) > 1 else ""
            return ("xnxx", found.group(1), f"https://www.xnxx.com/video-{found.group(1)}/{slug}")
        return None
    if host in X_HOSTS:
        # /<user>/status/<id> (also /i/status/<id>, .../video/1, .../photo/1)
        if len(parts) >= 3 and parts[1] in {"status", "statuses"} and parts[2].isdigit():
            return ("x", parts[2], f"https://x.com/{parts[0]}/status/{parts[2]}")
        if len(parts) >= 4 and parts[:2] == ["i", "web"] and parts[2] == "status" and parts[3].isdigit():
            return ("x", parts[3], f"https://x.com/i/status/{parts[3]}")
        return None
    if host in INSTAGRAM_HOSTS:
        # /reel/<code>, /reels/<code>, /p/<code>, /tv/<code>, optionally after /<user>/ ; /<user>/reels/ is a profile grid
        for index, part in enumerate(parts[:2]):
            if part in {"reel", "reels", "p", "tv"} and index + 1 < len(parts) and INSTAGRAM_CODE.match(parts[index + 1]):
                kind = "p" if part == "p" else "reel"
                return ("instagram", parts[index + 1], f"https://www.instagram.com/{kind}/{parts[index + 1]}/")
        return None
    if host in {"vm.tiktok.com", "vt.tiktok.com"} and len(parts) == 1:
        return ("tiktok-short", parts[0], f"https://{host}/{parts[0]}")
    if host in REDGIFS_HOSTS and len(parts) == 2 and parts[0] in {"watch", "ifr"}:
        gif = parts[1].lower()
        if REDGIFS_ID.match(gif):
            return ("redgifs", gif, f"https://www.redgifs.com/watch/{gif}")
    return None


def tab_videos(urls: Iterable[str]) -> List[str]:
    """Clean video links from all supported sites, in tab order, without duplicates."""
    seen, videos = set(), []
    for url in urls:
        found = video_link(url)
        if found and found[:2] not in seen:
            seen.add(found[:2])
            videos.append(found[2])
    return videos


def youtube_videos(urls: Iterable[str]) -> List[str]:
    """YouTube watch links only (kept for callers that want just YouTube)."""
    return [url for url in tab_videos(urls) if url.startswith("https://www.youtube.com/")]


def load_downloader(script: Path):
    spec = importlib.util.spec_from_file_location("download_video", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: List[str]) -> int:
    list_only = "--list" in argv
    passthrough = [arg for arg in argv if arg != "--list"]
    try:
        tabs = chrome_tab_urls()
    except RuntimeError as error:
        print(f"✗ {error}")
        return 3
    videos = tab_videos(tabs)
    print(f"Chrome: {len(tabs)} tab(s) open, {len(videos)} video(s) on supported sites (YouTube, Reddit, RedGifs, TikTok, Instagram, X, XNXX, Pornhub, xHamster).")
    for url in videos:
        print(f"  {url}")
    if list_only or not videos:
        return 0

    script = Path(__file__).with_name("download_video.py")
    convert = "--h264" in passthrough and "--audio-only" not in passthrough and "-a" not in passthrough
    # Dave (2026-12-16): download every video first; conversion starts only after the last download.
    args = passthrough + (["--no-convert"] if convert and len(videos) > 1 else [])
    failed, times, files, started = [], [], [], time.time()
    for number, url in enumerate(videos, 1):
        print(f"\n=== Download {number}/{len(videos)}: {url}", flush=True)
        begun = time.time()
        with tempfile.NamedTemporaryFile("r", suffix=".txt", encoding="utf-8") as record:
            env = dict(os.environ, VIDEO_RESULT_FILE=record.name)
            code = subprocess.run([sys.executable, "-B", str(script), url, *args], env=env).returncode
            got = [Path(line.strip()) for line in record.read().splitlines() if line.strip()]
        times.append((url, time.time() - begun, code == 0))
        files.extend(got)
        if code != 0:
            failed.append(url)
    downloaded_at = time.time()

    conversions = []
    if "--no-convert" in args and files:
        downloader = load_downloader(script)
        todo = [path for path in files if downloader.needs_h264(path)]
        print(f"\nAll downloads finished in {(downloaded_at - started) / 60:.1f} min. "
              f"{len(todo)} of {len(files)} file(s) need converting.", flush=True)
        for number, path in enumerate(todo, 1):
            print(f"\n=== Convert {number}/{len(todo)}: {path.name}", flush=True)
            begun = time.time()
            final = downloader.ensure_h264(path)
            conversions.append((final, time.time() - begun))

    finished = time.time()
    print(f"\nDone: {len(videos) - len(failed)} of {len(videos)} downloaded in {(downloaded_at - started) / 60:.1f} min"
          + (f", converted in {(finished - downloaded_at) / 60:.1f} min" if conversions else "")
          + f" ({(finished - started) / 60:.1f} min in all).")
    for url, seconds, ok in times:
        print(f"  {'✓' if ok else '✗'} download {seconds:6.0f} s  {url}")
    for path, seconds in conversions:
        print(f"  ✓ convert  {seconds:6.0f} s  {path.name}")
    for url in failed:
        print(f"  ✗ failed: {url}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
