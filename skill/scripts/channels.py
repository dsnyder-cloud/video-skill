#!/usr/bin/env python3
"""
YouTube channel subscriptions without the YouTube website.

Set a channel up once; its new videos are then downloaded into its own folder at the interval
you choose. Older videos can be listed and picked at any time.

Usage (through the launcher):
    run --channels defaults [options]       show or choose the defaults every new channel follows (asked for once)
    run --channels add URL [options]        set a channel up (nothing old is downloaded unless --latest N)
    run --channels list                     the channels and their settings
    run --channels set NAME [options]       change a channel's settings
    run --channels remove NAME              stop following (downloaded files stay)
    run --channels check [NAME] [--due]     look for new videos now (--due: only channels whose interval has passed)
    run --channels videos NAME [...]        list a channel's videos, newest first, numbered
    run --channels get NAME PICKS [...]     download older videos: numbers, ranges, IDs, links, --latest, --search, --since
    run --channels schedule on|off|status   the background check (a launchd agent on this Mac)
    run --channels log                      what the checks downloaded
    run --channels health-card [--output PNG]  visual read-only subscription report

Options for defaults, add and set (a channel follows the defaults wherever it has no choice of its own):
    --parent PATH      (defaults) the folder that holds one folder per channel; same as --folder "PATH/{channel}"
    --name NAME        (add, set) your own name for the channel (also the {channel} in folder and file names)
    --folder PATH      where the videos go; may contain {downloads} and {channel}
    --filename TEXT    file name without the ending: {title} {channel} {date} {date_long} {id}, or a yt-dlp template
    --every TIME       how often to look: 30m, 2h, 1d, 1w (15 minutes at least)
    --quality Q        best, 1080p, 720p, 480p, 360p
    --shorts / --no-shorts, --live / --no-live     also follow Shorts / finished live streams
    --audio / --no-audio                           save only the sound (MP3)
    --match TEXT / --skip TEXT                     only titles with / never titles with this text (regular expression)
    --pause / --resume                             (add, set)
    --default FIELD                                (set) give a choice back to the defaults: folder, filename, every,
                                                   quality, shorts, live, audio

The list of channels is personal: it is kept in channels.local.json next to settings.local.json
and is never committed.
"""

import argparse
import xml.etree.ElementTree as ET
from http.client import HTTPException
from urllib.request import Request, urlopen
import contextlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import fcntl
import importlib.util
import hashlib
import shutil
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parents[2]
SCRIPT = Path(__file__).with_name("download_video.py")
LABEL = "cloud.video-skill.channels"
TICK = 900  # the ordinary background agent wakes this often
STAGGER_HOURS = 24
HOUR_SECONDS = 3600
BASELINE = 50  # videos per tab taken as "already there" when a channel is set up
LOOK = 15  # newest videos per tab compared at each check
RETRY_FAST_TRIES = 5  # after these, retry at most daily; never forget a failed video
RETRY_LIMIT = 3  # extra failed videos per background wake, separate from normal group
REPORT_FAILURES = 3  # ask the person after three unsuccessful attempts
KEEP_HISTORY = 300
DISCOVERY_WORKERS = 2  # overlap read-only tab listings; media publication stays serial
LISTING_TIMEOUT = 90  # a stalled listing must not block all subscriptions
DEFAULTS = {"every": "1h", "folder": "{downloads}/{channel}", "filename": "{title}", "quality": None,
            "shorts": False, "live": False, "audio": False}
FIELDS = tuple(DEFAULTS)
QUALITIES = ("best", "1080p", "720p", "480p", "360p")
TABS = {"videos": "videos", "shorts": "shorts", "live": "streams"}
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
LOCKED = {"subscriber_only", "premium_only", "needs_auth", "private"}


class Problem(Exception):
    """Something to tell the person plainly; no traceback."""


# ---------------------------------------------------------------- settings and saved state

def state_file() -> Path:
    return Path(os.environ.get("VIDEO_CHANNELS_FILE") or BASE / "channels.local.json")


def runtime_dir() -> Path:
    folder = Path(os.environ.get("VIDEO_CHANNELS_RUNTIME") or BASE / ".runtime")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def local_settings_file() -> Path:
    return Path(os.environ.get("VIDEO_SETTINGS_LOCAL") or BASE / "settings.local.json")


def opt(chan: dict, settings: dict, field: str):
    """A channel's own choice, else the default."""
    return chan[field] if chan.get(field) is not None else settings["channels"].get(field)


def load_settings() -> dict:
    settings: dict = {}
    for path in (BASE / "settings.json", local_settings_file()):
        if path.exists():
            part = json.loads(path.read_text(encoding="utf-8"))
            channels = {**settings.get("channels", {}), **part.get("channels", {})}
            settings.update(part)
            settings["channels"] = channels
    settings["channels"] = {**DEFAULTS, **settings.get("channels", {})}
    settings.setdefault("download_folder", "~/Downloads")
    return settings


def downloader_args(settings: dict) -> List[str]:
    """The same defaults the launcher gives a single download."""
    args = []
    node = BASE / ".runtime/env/bin/node"
    if node.exists():
        args += ["--js-runtimes", f"node:{node}"]
    if settings.get("cookies_browser"):
        args += ["--auto-cookies", settings["cookies_browser"]]
    if settings.get("h264"):
        args.append("--h264")
    return args


def use_runtime() -> None:
    """Started by the background agent there is no launcher: put the skill's own tools first."""
    tools = BASE / ".runtime/env/bin"
    if tools.is_dir() and str(tools) not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = f"{tools}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}"
        runtime = runtime_dir()
        for name, sub in (("TMPDIR", "tmp"), ("XDG_CACHE_HOME", "cache")):
            (runtime / sub).mkdir(exist_ok=True)
            os.environ[name] = str(runtime / sub)
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"


@contextlib.contextmanager
def saved(write: bool = True):
    """The channel list, read and written under a lock so a background check and a command never overwrite each other."""
    path = state_file()
    with open(runtime_dir() / "channels-state.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data.setdefault("channels", {})
        yield data
        if write:
            temp = path.with_name(path.name + ".tmp")
            temp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            temp.replace(path)


@contextlib.contextmanager
def one_run_at_a_time(quiet: bool):
    lock = open(runtime_dir() / "channels-run.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        if quiet:
            raise SystemExit(0)
        raise Problem("Another channel check or download is still running. Try again when it has finished.")
    try:
        yield
    finally:
        lock.close()


def note(text: str) -> None:
    """One line in the activity log (only when something happened)."""
    with open(runtime_dir() / "channels.log", "a", encoding="utf-8") as log:
        log.write(f"{datetime.now():%Y-%m-%d %H:%M}  {text}\n")


# ---------------------------------------------------------------- small helpers

def parse_interval(text: str) -> int:
    """'30m', '2h', '1d', '1w' → seconds."""
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(m|min|mins|minutes?|h|hrs?|hours?|d|days?|w|weeks?)\s*", str(text).lower())
    if not found:
        raise Problem(f"I can't read the interval “{text}”. Write it like 30m, 2h, 1d or 1w.")
    seconds = int(float(found.group(1)) * {"m": 60, "h": 3600, "d": 86400, "w": 604800}[found.group(2)[0]])
    if seconds < TICK:
        raise Problem("The shortest interval is 15 minutes.")
    return seconds


def interval_words(text: str) -> str:
    seconds = parse_interval(text)
    for size, word in ((604800, "week"), (86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds % size == 0:
            count = seconds // size
            return f"every {word}" if count == 1 else f"every {count} {word}s"
    return f"every {seconds // 60} minutes"


def ago(stamp: Optional[float]) -> str:
    if not stamp:
        return "never"
    minutes = int((time.time() - stamp) / 60)
    if minutes < 1:
        return "just now"
    if minutes < 90:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // 1440} days ago"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "channel"


def clean_name(name: str) -> str:
    """A channel name that is safe as a folder name."""
    return re.sub(r"\s+", " ", re.sub(r'[/\\:*?"<>|]', " ", name)).strip(" .") or "Channel"


def name_template(filename: str, channel: str) -> Optional[str]:
    """The person's file name ({title} {channel} {date} {date_long} {id}) as a yt-dlp template; None for the plain title."""
    filename = (filename or "{title}").strip()
    for ending in (".%(ext)s", ".mp4", ".mkv", ".webm"):
        if filename.lower().endswith(ending):
            filename = filename[: -len(ending)]
    if filename == "{title}":
        return None  # the downloader's own naming, with its "Title [ID]" rule for two videos of one title
    if "%(" not in filename:
        filename = filename.replace("%", "%%")
    unknown = set(re.findall(r"\{(\w+)\}", filename)) - {"title", "channel", "date", "date_long", "id"}
    if unknown:
        raise Problem(f"I don't know {{{sorted(unknown)[0]}}} in a file name. Use {{title}}, {{channel}}, {{date}}, {{date_long}} or {{id}}.")
    filename = (filename.replace("{title}", "%(title)s").replace("{id}", "%(id)s")
                .replace("{date}", "%(upload_date>%Y-%m-%d)s")
                .replace("{date_long}", "%(upload_date>%b %-d)s, %(upload_date>%Y)s").replace("{channel}", clean_name(channel).replace("%", "%%")))
    if "/" in filename:
        raise Problem("A file name can't contain “/”. Put folders in --folder.")
    return filename + ".%(ext)s"


def folder_of(chan: dict, settings: dict) -> Path:
    text = opt(chan, settings, "folder")
    text = text.replace("{downloads}", settings["download_folder"]).replace("{channel}", clean_name(chan["name"]))
    return Path(text).expanduser()


def find(data: dict, wanted: str) -> Tuple[str, dict]:
    channels = data["channels"]
    key = wanted.strip().lower()
    exact = [k for k, c in channels.items() if key in
             (k, c["name"].lower(), (c.get("handle") or "").lower(), (c.get("handle") or "").lower().lstrip("@"), c["channel_id"].lower())]
    close = exact or [k for k, c in channels.items() if k.startswith(slug(key)) or key in c["name"].lower()]
    if len(close) == 1:
        return close[0], channels[close[0]]
    if not close:
        raise Problem(f"No channel called “{wanted}” is set up. See them with: run --channels list")
    raise Problem(f"“{wanted}” fits more than one channel: " + ", ".join(channels[k]["name"] for k in close))


# ---------------------------------------------------------------- reading YouTube

def channel_address(text: str) -> str:
    """Any way of naming a channel (link, @handle, channel ID, one of its videos) → the channel's address."""
    text = text.strip()
    if text.startswith("@") and "/" not in text:
        return f"https://www.youtube.com/{text}"
    if CHANNEL_ID.match(text):
        return f"https://www.youtube.com/channel/{text}"
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        raise Problem("Channels can be followed on YouTube only. Give a YouTube channel link, an @name or one of its videos.")
    parts = [part for part in parsed.path.split("/") if part]
    if parts and parts[0].startswith("@"):
        return f"https://www.youtube.com/{parts[0]}"
    if len(parts) >= 2 and parts[0] in ("channel", "c", "user"):
        return f"https://www.youtube.com/{parts[0]}/{parts[1]}"
    video = None
    if host == "youtu.be" and parts:
        video = parts[0]
    elif parts and parts[0] == "watch":
        video = (parse_qs(parsed.query).get("v") or [None])[0]
    elif len(parts) >= 2 and parts[0] in ("shorts", "live", "embed"):
        video = parts[1]
    if video and VIDEO_ID.match(video):
        node = BASE / ".runtime/env/bin/node"
        result = subprocess.run(["yt-dlp", *(["--js-runtimes", f"node:{node}"] if node.exists() else []),
                                 "--no-playlist", "--skip-download", "--print", "channel_url",
                                 f"https://www.youtube.com/watch?v={video}"], capture_output=True, text=True)
        found = result.stdout.strip().splitlines()
        if result.returncode == 0 and found and found[-1].startswith("https://"):
            return found[-1]
        raise Problem("I couldn't find that video's channel. Give the channel's own link or @name.")
    raise Problem("That link is not a channel. Give a YouTube channel link, an @name or one of its videos.")


def listing(address: str, tab: str, limit: Optional[int]) -> Tuple[dict, List[dict]]:
    """A channel tab's videos, newest first, without opening each video (about a second per 100)."""
    cmd = ["yt-dlp", "--flat-playlist", "--extractor-args", "youtubetab:approximate_date", "-J"]
    if limit:
        cmd += ["--playlist-end", str(limit)]
    try:
        result = subprocess.run(cmd + [f"{address}/{TABS[tab]}"], capture_output=True, text=True,
                                timeout=LISTING_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Problem("YouTube channel listing timed out; try the next check.") from None
    if result.returncode != 0:
        error = (result.stderr.strip().splitlines() or ["yt-dlp failed"])[-1]
        if "does not have a" in error and "tab" in error:
            return {}, []
        raise Problem(f"YouTube would not list the channel: {error}")
    info = json.loads(result.stdout)
    entries = [{"id": e["id"], "title": e.get("title") or e["id"], "duration": e.get("duration"),
                "timestamp": e.get("timestamp"), "live_status": e.get("live_status"),
                "availability": e.get("availability"), "tab": tab}
               for e in info.get("entries") or [] if e and VIDEO_ID.match(e.get("id") or "")]
    return info, entries


def tabs_of(chan: dict, settings: dict) -> List[str]:
    return ["videos"] + [tab for tab in ("shorts", "live") if opt(chan, settings, tab)]


def wanted(entry: dict, chan: dict) -> bool:
    title = entry["title"]
    if chan.get("match") and not re.search(chan["match"], title, re.I):
        return False
    return not (chan.get("skip") and re.search(chan["skip"], title, re.I))


# ---------------------------------------------------------------- downloading

def load_downloader():
    spec = importlib.util.spec_from_file_location("download_video", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))
    spec.loader.exec_module(module)
    return module


def published_metadata(channel_id: str) -> Dict[str, dict]:
    """Publication day and creator-written description from the exact channel feed."""
    if not CHANNEL_ID.fullmatch(channel_id):
        return {}
    try:
        url = "https://www.youtube.com/feeds/videos.xml?channel_id=" + channel_id
        with urlopen(url, timeout=12) as response:
            feed = ET.fromstring(response.read(2_000_000))
        entries = {}
        for entry in feed.findall("{http://www.w3.org/2005/Atom}entry"):
            video = entry.findtext("{http://www.youtube.com/xml/schemas/2015}videoId") or ""
            if not VIDEO_ID.fullmatch(video):
                continue
            stamp = entry.findtext("{http://www.w3.org/2005/Atom}published")
            description = entry.findtext("{http://search.yahoo.com/mrss/}group/{http://search.yahoo.com/mrss/}description")
            date = None
            if stamp:
                try:
                    parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    if parsed.tzinfo:
                        date = parsed.astimezone(timezone.utc).date().isoformat()
                except ValueError:
                    pass
            entries[video] = {"date": date, "description": description}
        return entries
    except (OSError, ValueError, ET.ParseError, HTTPException):
        return {}


def watch_metadata(video_id: str) -> dict:
    """Read metadata only; never download media or take descriptions of other videos."""
    if not VIDEO_ID.fullmatch(video_id):
        return {}
    try:
        with urlopen("https://www.youtube.com/watch?v=" + video_id, timeout=12) as response:
            page = response.read(4_000_000).decode("utf-8", "replace")
        if not re.search(r'"videoId"\s*:\s*"' + re.escape(video_id) + r'"', page):
            return {}
        description = None
        # Use the player response's own exact video identity, not page snippets,
        # recommendations, comments, or search results.
        for match in re.finditer(r'\bytInitialPlayerResponse\s*=\s*', page):
            try:
                player, _ = json.JSONDecoder().raw_decode(page, match.end())
                details = player.get("videoDetails") or {}
                if details.get("videoId") == video_id:
                    description = details.get("shortDescription")
                    break
            except (ValueError, AttributeError):
                continue
        date = None
        stamp = re.search(r'<meta itemprop="datePublished" content="([^"]+)"', page)
        if stamp:
            try:
                value = datetime.fromisoformat(stamp[1].replace("Z", "+00:00"))
                if value.tzinfo:
                    date = value.astimezone(timezone.utc).date().isoformat()
            except ValueError:
                pass
        return {"date": date, "description": description}
    except (OSError, ValueError, HTTPException):
        return {}


def xml_text(value) -> str:
    """Keep text, including newlines, but reject illegal XML 1.0 code points."""
    if not isinstance(value, str):
        return ""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", value)


def release_sidecars(chan: dict, rows: list) -> Tuple[int, int]:
    """Create missing episode NFOs, including the source description as plot when available."""
    metadata = None
    made = errors = 0
    for row in rows:
        if not row.get("file"):
            continue
        video = Path(row["file"])
        dest = video.with_suffix(".nfo")
        try:
            if video.suffix.lower() != ".mp4" or not video.is_file() or dest.exists():
                continue
            if metadata is None:
                metadata = published_metadata(chan["channel_id"])
            info = metadata.get(row["id"], {})
            date = info.get("date")
            description = xml_text(info.get("description")).strip()
            if not date or not description:
                watched = watch_metadata(row["id"])
                date = date or watched.get("date")
                description = description or xml_text(watched.get("description")).strip()
            source = "youtube_published"
            if not date:
                # Both built-in upload date formats, optionally followed by the collision ID.
                stem = re.sub(r" \[[\w-]{11}\]$", "", video.stem)
                match = re.search(r"(\d{4}-\d{2}-\d{2})$", stem)
                if match:
                    date = datetime.strptime(match.group(1), "%Y-%m-%d").date().isoformat()
                else:
                    match = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{1,2}), (\d{4})$", stem)
                    if not match:
                        raise ValueError("no date")
                    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
                    date = datetime(int(match[3]), months.index(match[1]) + 1, int(match[2])).date().isoformat()
                source = "youtube_upload_date"
            root = ET.Element("episodedetails")
            for field, value in (("title", row["title"]), ("showtitle", chan["name"]), ("aired", date),
                                 ("premiered", date), ("datesource", source)):
                ET.SubElement(root, field).text = xml_text(value)
            if description:
                ET.SubElement(root, "plot").text = description
            ET.SubElement(root, "uniqueid", type="youtube", default="true").text = row["id"]
            raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            ET.fromstring(raw)
            with dest.open("xb") as output:
                output.write(raw)
            made += 1
        except FileExistsError:
            continue
        except (OSError, ValueError, ET.ParseError) as error:
            print(f"Sidecar unavailable for {row['id']}: {error}", file=sys.stderr)
            errors += 1
    return made, errors


def cmd_sidecars(args, settings) -> int:
    with saved(write=False) as data:
        selected = [find(data, args.channel)[1]] if args.channel else list(data["channels"].values())
    made = errors = 0
    for chan in selected:
        count, bad = release_sidecars(chan, chan["downloaded"])
        made += count
        errors += bad
    print(f"Release sidecars created: {made}. Issues: {errors}.")
    return int(bool(errors))


# A channel download's sidecar matches Tag and Cove's shared thumbnail convention.
THUMB_SIZES = ("maxresdefault.jpg", "hq720.jpg", "sddefault.jpg", "hqdefault.jpg")
THUMB_VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


def thumbnail_jpeg(raw: bytes) -> Optional[bytes]:
    """Reject unavailable-size placeholders; normalize a real JPEG to 960x540."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,width,height", "-of", "json", "-i", "pipe:0"],
        input=raw, capture_output=True, timeout=12)
    if probe.returncode:
        return None
    streams = json.loads(probe.stdout).get("streams", [])
    if not streams:
        return None
    image = streams[0]
    if image.get("codec_name") != "mjpeg" or image.get("width", 0) < 480 or image.get("height", 0) < 270:
        return None
    for quality in ("3", "6", "9"):
        converted = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-vf",
             "scale=960:540:force_original_aspect_ratio=increase,crop=960:540,setsar=1",
             "-frames:v", "1", "-c:v", "mjpeg", "-q:v", quality,
             "-f", "image2pipe", "pipe:1"], input=raw, capture_output=True, timeout=15)
        jpeg = converted.stdout
        if converted.returncode == 0 and 4 < len(jpeg) < 500_000 and jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9"):
            return jpeg
    return None


def youtube_thumbnail(video_id: str) -> Optional[bytes]:
    """Fetch only the public artwork for this exact YouTube ID, never the video."""
    if not VIDEO_ID.fullmatch(video_id):
        return None
    prefix = "https://i.ytimg.com/vi/" + video_id + "/"
    for size in THUMB_SIZES:
        try:
            request = Request(prefix + size, headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(request, timeout=10) as response:
                if not response.geturl().startswith(prefix):
                    continue
                raw = response.read(8_000_001)
            if len(raw) > 8_000_000 or not raw.startswith(b"\xff\xd8"):
                continue
            jpeg = thumbnail_jpeg(raw)
            if jpeg:
                return jpeg
        except (OSError, ValueError, HTTPException, subprocess.SubprocessError):
            continue
    return None


def save_youtube_thumbnail(video: Path, video_id: str, folder: Path) -> bool:
    """Install beside a newly downloaded video; never let artwork failure fail the download."""
    if video.suffix.lower() not in THUMB_VIDEO_EXTS:
        return False
    temp = None
    try:
        if video.is_symlink() or not video.is_file() or not video.resolve().is_relative_to(folder.resolve()):
            return False
        dest = video.with_name("." + video.name + ".jpg")
        if dest.is_symlink() or (dest.exists() and not dest.is_file()):
            return False
        jpeg = youtube_thumbnail(video_id)
        if not jpeg:
            print(f"YouTube thumbnail unavailable for {video_id}; leaving fallback artwork to Tag.", file=sys.stderr)
            return False
        # Tag may have already generated a frame while a batch was converting.
        # The downloader reports only new files, so prefer YouTube's original for those.
        with tempfile.NamedTemporaryFile(prefix=".youtube-thumbnail-", suffix=".tmp", dir=video.parent, delete=False) as output:
            temp = Path(output.name)
            output.write(jpeg)
            output.flush()
            os.fsync(output.fileno())
        if dest.is_symlink() or (dest.exists() and not dest.is_file()):
            return False
        os.chmod(temp, 0o644)
        os.replace(temp, dest)
        temp = None
        print(f"YouTube thumbnail: {dest.name}")
        return True
    except (OSError, ValueError, HTTPException, subprocess.SubprocessError) as error:
        print(f"YouTube thumbnail unavailable for {video_id}: {type(error).__name__}; leaving fallback artwork to Tag.", file=sys.stderr)
        return False
    finally:
        if temp is not None:
            with contextlib.suppress(OSError):
                temp.unlink()


def has_new_video(chan: dict, settings: dict, results) -> bool:
    """Successful downloader results contain actual new files, not skipped videos."""
    if opt(chan, settings, "audio"):
        return False
    try:
        folder = folder_of(chan, settings).resolve()
    except (OSError, RuntimeError):
        return False
    for _, ok, files in results:
        if not ok:
            continue
        for path in files:
            try:
                if (path.suffix.lower() in THUMB_VIDEO_EXTS and path.is_file() and not path.is_symlink()
                        and path.resolve().is_relative_to(folder)):
                    return True
            except (OSError, RuntimeError):
                continue
    return False


def after_download(chan: dict, settings: dict, results) -> None:
    """Optionally ask a local catalog to refresh once per completed video batch.

    A hook failure does not fail the download or cause it to be downloaded again.
    The command is a local settings array, never constructed from channel titles.
    """
    command = settings["channels"].get("after_download")
    if not command:
        return
    if not isinstance(command, list) or not all(isinstance(arg, str) for arg in command) or not command[0]:
        print("Channel after_download must be a command argument list in local settings.", file=sys.stderr)
        return
    try:
        folder = folder_of(chan, settings)
        if not has_new_video(chan, settings, results):
            return
        result = subprocess.run(command, env=dict(os.environ, VIDEO_CHANNEL_FOLDER=str(folder)), timeout=90)
        if result.returncode:
            note(f"Post-download catalog refresh failed ({result.returncode}); videos retained.")
        else:
            note(f"Post-download catalog refresh completed for {chan['name']}.")
    except (OSError, subprocess.SubprocessError) as error:
        # A log failure on a full/offline drive is no reason to lose a successful download.
        with contextlib.suppress(OSError):
            note(f"Post-download catalog refresh unavailable ({type(error).__name__}); videos retained.")


def after_batch(settings: dict, changed: bool) -> None:
    """Send one optional, generic notification when a subscription batch added video.

    This is independent of per-channel catalog refreshes. Never send filenames,
    channel names or title text. Notification failures never cause redownloads.
    """
    command = settings["channels"].get("after_batch")
    if not changed or not command:
        return
    if not isinstance(command, list) or not all(isinstance(arg, str) for arg in command) or not command[0]:
        print("Channel after_batch must be a command argument list in local settings.", file=sys.stderr)
        return
    try:
        env = dict(os.environ)
        env.pop("VIDEO_CHANNEL_FOLDER", None)
        result = subprocess.run(command, env=env, capture_output=True, timeout=90)
        if result.returncode:
            note(f"Post-batch notification failed ({result.returncode}); videos retained.")
        else:
            note("Post-batch notification completed.")
    except (OSError, subprocess.SubprocessError) as error:
        with contextlib.suppress(OSError):
            note(f"Post-batch notification unavailable ({type(error).__name__}); videos retained.")


def staged_folder(chan: dict, entry: dict) -> Path:
    """Local runtime storage, isolated by verified channel and video IDs."""
    channel, video = chan.get("channel_id", ""), entry["id"]
    if not CHANNEL_ID.fullmatch(channel) or not VIDEO_ID.fullmatch(video):
        raise Problem("Invalid channel or video ID for staging.")
    return runtime_dir() / "channel-staging" / channel / video


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    stream = path.open("rb")
    try:
        while chunk := stream.read(8 * 1024 * 1024):
            digest.update(chunk)
    finally:
        # An SMB close may fail after all reads succeeded. The hash still
        # describes every byte actually read; a short read fails verification.
        with contextlib.suppress(OSError):
            stream.close()
    return digest.hexdigest()


def publish_staged(source: Path, folder: Path, video: str, expected: str) -> Path:
    """Copy a finished file, verify full readback, then publish without overwriting."""
    if folder.is_absolute() and len(folder.parts)>2 and folder.parts[1]=="Volumes" and not os.path.ismount(Path("/Volumes")/folder.parts[2]):
        raise OSError("Destination volume is not mounted")
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / source.name
    size = source.stat().st_size
    def matches(path):
        return path.is_file() and path.stat().st_size == size and file_hash(path) == expected
    if destination.exists():
        if matches(destination):
            return destination
        destination = destination.with_name(f"{destination.stem} [{video}]{destination.suffix}")
        if destination.exists():
            if matches(destination):
                return destination
            raise OSError("A different video already uses the destination name")
    fd, name = tempfile.mkstemp(prefix=".video-publish-", suffix=".tmp", dir=folder)
    os.close(fd)
    temporary = Path(name)
    reserved = False
    try:
        try:
            shutil.copyfile(source, temporary)
        except OSError:
            # NAS writes can report a bad descriptor on closing a complete
            # file. Never mark it successful without size and hash readback.
            pass
        if not matches(temporary):
            raise OSError("NAS write did not verify")
        # Reserve the exact name exclusively; never overwrite another file.
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        reserved = True
        os.close(fd)
        os.replace(temporary, destination)
        if not matches(destination):
            raise OSError("Published NAS copy did not verify")
        reserved = False
        return destination
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink()
        if reserved:
            with contextlib.suppress(OSError):
                destination.unlink()


def download_failure(text: str, code: int) -> str:
    """Translate downloader errors to actionable, non-secret reasons."""
    low=text.lower()
    rules=[
        (("no space left","disk quota","staging reserve"),"Insufficient local disk space"),
        (("bad file descriptor","invalid argument","input/output error","read-only file system","nas write did not verify","destination volume is not mounted"),"Storage or NAS write failed"),
        (("could not copy chrome","cookies database","operation not permitted","permission denied","keychain"),"Browser sign-in or filesystem permission denied"),
        (("confirm your age","age-restricted","age restricted"),"YouTube requires age verification"),
        (("confirm you're not a bot","sign in","login required","authentication required"),"YouTube sign-in required"),
        (("private video","members-only","only available to members","subscriber-only"),"Video is private or members-only"),
        (("video unavailable","video has been removed","deleted video","not available in your country"),"Video unavailable or removed"),
        (("http error 429","too many requests","rate limit"),"YouTube rate limit (HTTP 429)"),
        (("http error 403","forbidden"),"YouTube denied the request (HTTP 403)"),
        (("http error 416","requested range not satisfiable"),"Download resume range rejected (HTTP 416)"),
        (("timed out","timeout","connection reset","connection refused","network is unreachable","temporary failure","unable to download webpage"),"Network connection or timeout"),
        (("ffmpeg","postprocessing","conversion","merge failed"),"Video/audio merge or conversion failed"),
    ]
    for needles,reason in rules:
        if any(needle in low for needle in needles):
            return reason
    status=re.search(r"http(?: error)?\s+(\d{3})",low)
    if status:
        return f"Video provider returned HTTP {status.group(1)}"
    return f"Download exited unsuccessfully (code {code}; no specific reason returned)"


def run_video(entry: dict, args: List[str]) -> Tuple[int,List[Path]]:
    """Capture only a bounded error summary instead of storing raw auth logs."""
    with tempfile.NamedTemporaryFile("r",suffix=".txt",encoding="utf-8") as result, tempfile.TemporaryFile(mode="w+t",encoding="utf-8") as output:
        env=dict(os.environ,VIDEO_RESULT_FILE=result.name)
        done=subprocess.run([sys.executable,"-B",str(SCRIPT),f"https://www.youtube.com/watch?v={entry['id']}",*args],env=env,stdout=output,stderr=subprocess.STDOUT)
        files=[Path(line.strip()) for line in result.read().splitlines() if line.strip()]
        if done.returncode:
            output.seek(0)
            error_lines=[]
            for line in output:
                if any(word in line.lower() for word in ("error","failed","warning","denied","unavailable","timed out","sign in")):
                    error_lines.append(line[:500])
                    error_lines=error_lines[-30:]
            entry["_failure_reason"]=download_failure(" ".join(error_lines),done.returncode)
            print(f"Download failed: {entry['_failure_reason']}",flush=True)
        else:
            for path in files:
                print(f"File: {path}",flush=True)
        return done.returncode,files


def staged_download(entry: dict, chan: dict, args: List[str], folder: Path, reserve: int = 0) -> Tuple[bool,List[Path]]:
    """Reuse a completed local file if publishing it to the destination fails."""
    local = staged_folder(chan, entry)
    local.mkdir(parents=True, exist_ok=True)
    receipt = local / "finished.json"
    rows = None
    try:
        candidate = json.loads(receipt.read_text())
        if candidate and all(Path(r["name"]).name == r["name"] and (local/r["name"]).is_file()
                             and (local/r["name"]).stat().st_size == r["size"]
                             and file_hash(local/r["name"]) == r["sha256"] for r in candidate):
            rows = candidate
    except (OSError,ValueError,KeyError,TypeError):
        pass
    if rows is None:
        if shutil.disk_usage(local).free < reserve:
            raise OSError("Local staging reserve would be exceeded")
        local_args = list(args)
        local_args[local_args.index("-o")+1] = str(local)
        code,files=run_video(entry,local_args)
        if code or not files or any(path.parent.resolve()!=local.resolve() or not path.is_file() or not path.stat().st_size for path in files):
            entry.setdefault("_failure_reason","Downloader did not produce a complete local file")
            return False,[]
        rows = [{"name":path.name,"size":path.stat().st_size,"sha256":file_hash(path)} for path in files]
        temporary = receipt.with_suffix(".new")
        temporary.write_text(json.dumps(rows,ensure_ascii=False))
        temporary.replace(receipt)
    try:
        return True,[publish_staged(local/r["name"],folder,entry["id"],r["sha256"]) for r in rows]
    except OSError as error:
        entry["_failure_reason"]="NAS publication failed; verified local video retained for retry"
        if "not mounted" in str(error):
            entry["_failure_reason"]="NAS destination is not mounted; local video retained"
        note(f"{chan['name']}: publication failed for {entry['id']}; finished local file kept for retry ({type(error).__name__}).")
        return False,[]


def fetch(entries: List[dict], chan: dict, settings: dict) -> List[Tuple[dict, bool, List[Path]]]:
    """Download the entries in order. Every download finishes before any conversion starts."""
    folder = folder_of(chan, settings)
    args = downloader_args(settings) + ["-o", str(folder)]
    template = name_template(opt(chan, settings, "filename"), chan["name"])
    if template:
        args += ["--output-template", template]
    audio = opt(chan, settings, "audio")
    if audio:
        args.append("--audio-only")
    elif opt(chan, settings, "quality"):
        args += ["--quality", opt(chan, settings, "quality")]
    stage = bool(settings["channels"].get("stage_downloads"))
    later = "--h264" in args and not audio and len(entries) > 1 and not stage
    if later:
        args.append("--no-convert")
    results = []
    for number, entry in enumerate(entries, 1):
        print(f"\n=== {chan['name']} {number}/{len(entries)}: {entry['title']}", flush=True)
        if stage:
            try:
                ok,files=staged_download(entry,chan,args,folder,int(settings["channels"].get("stage_min_free_bytes",0)))
            except (OSError,Problem) as error:
                entry["_failure_reason"]=download_failure(str(error),1)
                note(f"{chan['name']}: staging unavailable ({type(error).__name__}); will retry.")
                ok,files=False,[]
            results.append((entry,ok,files))
            continue
        code,files=run_video(entry,args)
        results.append((entry, code == 0, files))
    if later:
        downloader = load_downloader()
        for _, _, files in results:
            for index, path in enumerate(files):
                if downloader.needs_h264(path):
                    print(f"\n=== Convert: {path.name}", flush=True)
                    files[index] = downloader.ensure_h264(path)
    if not audio and settings["channels"].get("youtube_thumbnails", True):
        for entry, ok, files in results:
            if ok:
                for path in files:
                    save_youtube_thumbnail(path, entry["id"], folder)
    if settings["channels"].get("release_nfo"):
        release_sidecars(chan, [dict(entry, file=str(path)) for entry, ok, files in results if ok for path in files])
    after_download(chan, settings, results)
    return results


def record(key: str, results, counted_as_new: bool) -> Tuple[int, int]:
    """Write what happened to each video into the saved list; returns (downloaded, failed)."""
    good = bad = 0
    cleanup=[]
    with saved() as data:
        chan = data["channels"].get(key)
        if chan is None:
            return 0, 0
        retry_after=chan.setdefault("retry_after",{})
        details=chan.setdefault("failure_details",{})
        for entry, ok, files in results:
            if ok:
                good += 1
                chan["failed"].pop(entry["id"], None)
                retry_after.pop(entry["id"],None)
                details.pop(entry["id"],None)
                chan.get("skipped_failed",{}).pop(entry["id"],None)
                if chan.get("channel_id") and CHANNEL_ID.fullmatch(chan["channel_id"]) and VIDEO_ID.fullmatch(entry["id"]):
                    cleanup.append(staged_folder(chan,entry))
                if entry["id"] not in chan["seen"]:
                    chan["seen"].append(entry["id"])
                chan["downloaded"].append({"id": entry["id"], "title": entry["title"], "at": int(time.time()),
                                           "file": str(files[0]) if files else None})
                note(f"{chan['name']}: {'new video' if counted_as_new else 'downloaded'} “{entry['title']}”"
                     + (f" → {files[0]}" if files else ""))
            else:
                bad += 1
                tries = chan["failed"].get(entry["id"], 0) + 1
                chan["failed"][entry["id"]] = tries
                now=int(time.time())
                retry_after[entry["id"]]=now+(86400 if tries>=RETRY_FAST_TRIES else TICK*(2**(tries-1)))
                previous=details.get(entry["id"],{})
                reason=entry.get("_failure_reason") or "Download failed; specific reason not returned by downloader"
                details[entry["id"]]={"title":entry.get("title") or entry["id"],"reason":reason,
                                      "first":previous.get("first",now),"last":now}
                note(f"{chan['name']}: could not download “{entry['title']}” ({entry['id']}); {reason}; retry queued (attempt {tries})")
        chan["downloaded"] = chan["downloaded"][-KEEP_HISTORY:]
    # Only discard a local completed file once channel history was saved.
    for directory in cleanup:
        if directory.is_dir() and (directory/"finished.json").is_file():
            shutil.rmtree(directory,ignore_errors=True)
    return good, bad


def discovery_signature(chan: dict, settings: dict) -> tuple:
    """Immutable input for a read-only discovery task; never share channel state."""
    return chan["address"], tuple(tabs_of(chan, settings)), chan["channel_id"]


def discover_tabs(signature: tuple) -> list:
    """No download, saved-state access, media paths or writes in the worker."""
    address, tabs, _ = signature
    return [entry for tab in tabs for entry in listing(address, tab, LOOK)[1]]


@contextlib.contextmanager
def prefetched_channels(plan):
    """Look ahead by at most two channel probes while keeping the writer ordered.

    Only a listing request runs in the worker; no metadata side effects, state,
    downloads, publication or notifications can be touched by it.
    """
    with ThreadPoolExecutor(max_workers=DISCOVERY_WORKERS) as pool:
        remaining = iter(plan)
        pending = deque()

        def submit_next():
            try:
                key, signature = next(remaining)
            except StopIteration:
                return
            pending.append((key, signature, pool.submit(discover_tabs, signature)))

        for _ in range(DISCOVERY_WORKERS):
            submit_next()

        def ordered():
            while pending:
                key, signature, future = pending.popleft()
                # Resolve the current probe before refilling the bounded window;
                # the remaining probes can run while the writer handles this one.
                try:
                    entries = future.result()
                    prefetched = (signature, entries, None)
                except Problem as error:
                    prefetched = (signature, None, error)
                submit_next()
                yield key, prefetched
        try:
            yield ordered()
        finally:
            for _, _, future in pending:
                future.cancel()


def check_channel(key: str, settings: dict, automatic: bool = False,
                  prefetched=None, allow_paused: bool = True) -> Tuple[int, int, bool]:
    # Read the current channel after discovery: a concurrent remove/pause is
    # honored, and a changed address or tab selection invalidates the probe.
    with saved(write=False) as data:
        current = data["channels"].get(key)
        if current is None or (current.get("paused") and not allow_paused):
            return 0, 0, False
        chan = json.loads(json.dumps(current))
    signature = discovery_signature(chan, settings)
    if prefetched is not None and prefetched[0] == signature:
        _, listed, error = prefetched
        if error is not None:
            raise error
    else:
        listed = discover_tabs(signature)
    seen, fresh, skipped = set(chan["seen"]), [], []
    already_downloaded = {item["id"] for item in chan["downloaded"]}
    failed_all = set(chan["failed"]) - already_downloaded
    failed = failed_all
    if automatic:
        eligible=sorted(failed_all,key=lambda v:(chan.get("retry_after",{}).get(v,0),v))
        failed=set(v for v in eligible[:RETRY_LIMIT] if chan.get("retry_after",{}).get(v,0)<=time.time())
    observed = set()
    for entry in listed:
        video = entry["id"]
        if video in observed:
            continue
        observed.add(video)
        if (video in failed_all and video not in failed) or (video in seen and video not in failed) or entry["live_status"] in ("is_upcoming", "is_live"):
            continue  # premieres and running streams are taken once they are finished videos
        if entry["availability"] in LOCKED or not wanted(entry, chan):
            if video not in failed_all:
                skipped.append(video)
        else:
            fresh.append(entry)
    # An explicitly requested older video can fail after it was already in the
    # subscription baseline or has fallen outside the recent listing. Retry the
    # exact recorded ID; do not treat it as a new subscription upload.
    for video in chan["failed"]:
        if video in failed and video not in observed and VIDEO_ID.fullmatch(video):
            fresh.append({"id": video, "title": video, "tab": "videos"})
    fresh = fill_pick_metadata(chan, fresh)
    fresh.reverse()  # oldest first, so files appear in the order they were published
    results = fetch(fresh, chan, settings) if fresh else []
    good, bad = record(key, results, counted_as_new=True)
    with saved() as data:
        if key in data["channels"]:
            now = data["channels"][key]
            now["seen"] += [video for video in skipped if video not in now["seen"]]
            for video in [*skipped, *already_downloaded]:
                now["failed"].pop(video, None)
                now.get("failure_details",{}).pop(video,None)
                now.get("retry_after",{}).pop(video,None)
            now["last_check"] = int(time.time())
    return good, bad, has_new_video(chan, settings, results)


# ---------------------------------------------------------------- commands

def apply_options(chan: dict, args) -> List[str]:
    """Copy the options into a channel (or into the defaults); returns what changed, in words."""
    said = []
    if getattr(args, "name", None):
        chan["name"] = clean_name(args.name)
        said.append(f"name “{chan['name']}”")
    if getattr(args, "parent", None):
        args.folder = args.parent.rstrip("/") + "/{channel}"
    if args.folder is not None:
        chan["folder"] = args.folder or None
        said.append(f"folder {args.folder}" if args.folder else "folder")
    if args.filename is not None:
        name_template(args.filename or "{title}", chan.get("name", "x"))  # refuse a bad one now, not at the next check
        chan["filename"] = args.filename or None
        said.append(f"file name {args.filename}" if args.filename else "file name")
    if args.every:
        parse_interval(args.every)
        chan["every"] = args.every.strip().lower()
        said.append(interval_words(chan["every"]))
    if args.quality:
        chan["quality"] = args.quality
        said.append(f"quality {args.quality}")
    for field in ("shorts", "live", "audio"):
        value = getattr(args, field)
        if value is not None:
            chan[field] = value
            said.append(f"{field} {'on' if value else 'off'}")
    for field in ("match", "skip"):
        value = getattr(args, field, None)
        if value is not None:
            if value:
                try:
                    re.compile(value)
                except re.error as error:
                    raise Problem(f"--{field} is not a valid pattern: {error}")
            chan[field] = value or None
            said.append(f"{field} “{value}”" if value else f"no {field}")
    if getattr(args, "pause", None) is not None:
        chan["paused"] = args.pause
        said.append("paused" if args.pause else "following again")
    for field in getattr(args, "default", None) or []:
        chan[field] = None
        said.append(f"{field} follows the defaults")
    return said


def describe(chan: dict, settings: dict) -> str:
    every = opt(chan, settings, "every")
    extras = [word for word, field in (("Shorts", "shorts"), ("live streams", "live"), ("sound only", "audio"))
              if opt(chan, settings, field)]
    own = [field for field in FIELDS if chan.get(field) is not None]
    lines = [f"{chan['name']}" + ("  (paused)" if chan.get("paused") else ""),
             f"    Channel:   {chan.get('handle') or chan['channel_id']}  {chan['address']}",
             f"    Folder:    {folder_of(chan, settings)}",
             f"    File name: {opt(chan, settings, 'filename')}",
             f"    Checked:   {interval_words(every)}, last {ago(chan.get('last_check'))}",
             f"    Quality:   {opt(chan, settings, 'quality') or 'best'}" + (f"; also {', '.join(extras)}" if extras else ""),
             "    Its own choices: " + (", ".join(own) if own else "none, it follows the defaults")]
    if chan.get("match") or chan.get("skip"):
        lines.append("    Titles:    " + "; ".join(f"{word} “{chan[field]}”" for field, word in (("match", "only with"), ("skip", "never with"))
                                                   if chan.get(field)))
    lines.append(f"    Downloaded: {len(chan['downloaded'])}" + (f"; waiting to retry: {len(chan['failed'])}" if chan["failed"] else ""))
    return "\n".join(lines)


ASK_FIRST = """The defaults for channels have not been chosen yet. Ask the person these once, then save the answers:
  1. Parent folder: where should channels go? Each channel gets its own folder inside it.
     (Standard: a folder per channel inside the downloads folder, {downloads}.)
  2. File names: {title} (standard), or with the date or channel, e.g. "{date} {title}" or "{channel} - {title}".
     Pieces: {title} {channel} {date} {id}.
  3. How often to look for new videos: e.g. 30m, 1h (standard), 6h, 1d.
  4. Quality: best (standard), 1080p, 720p, 480p, 360p.
  5. Also Shorts? Also finished live streams? (Standard: neither.)
Save them with, for example:
  run --channels defaults --parent "~/Movies/YouTube" --filename "{date} {title}" --every 1h --quality best --no-shorts --no-live
or keep every standard choice with:  run --channels defaults --standard
Then run the add command again. A single channel can still differ: give the same options to add or set."""


def defaults_text(settings: dict) -> str:
    d = settings["channels"]
    extras = [word for word, field in (("Shorts", "shorts"), ("finished live streams", "live"), ("sound only", "audio")) if d.get(field)]
    return "\n".join([
        "Defaults for channels" + ("" if d.get("chosen") else "  (standard; not chosen yet)"),
        f"    Folder:    {d['folder']}".replace("{downloads}", settings["download_folder"]),
        f"    File name: {d['filename']}",
        f"    Checked:   {interval_words(d['every'])}",
        f"    Quality:   {d.get('quality') or 'best'}" + (f"; also {', '.join(extras)}" if extras else "")])


def cmd_defaults(args, settings) -> int:
    chosen: dict = {}
    said = apply_options(chosen, args)
    if not said and not args.standard:
        print(defaults_text(settings))
        if not settings["channels"].get("chosen"):
            print("\n" + ASK_FIRST)
        return 0
    if "{channel}" not in (chosen.get("folder") or "{channel}"):
        print("Note: without {channel} in the folder, every channel's videos go into that one folder.")
    path = local_settings_file()
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data["channels"] = {**data.get("channels", {}), **{k: v for k, v in chosen.items() if v is not None}, "chosen": True}
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)
    print(defaults_text(load_settings()))
    print("Saved. Channels without a choice of their own follow these, also the ones already set up.")
    return 0


def cmd_add(args, settings) -> int:
    if not settings["channels"].get("chosen"):
        print(ASK_FIRST)
        return 4
    address = channel_address(args.channel)
    info, entries = listing(address, "videos", BASELINE)
    if not info.get("channel_id"):
        raise Problem("I couldn't read that channel. Check the link.")
    chan = {"name": clean_name(info.get("channel") or info.get("uploader") or info["channel_id"]),
            "channel_id": info["channel_id"], "handle": info.get("uploader_id"),
            "address": f"https://www.youtube.com/channel/{info['channel_id']}",
            "added": int(time.time()), "last_check": int(time.time()), "seen": [], "failed": {}, "downloaded": []}
    apply_options(chan, args)
    for tab in tabs_of(chan, settings)[1:]:
        entries += listing(chan["address"], tab, BASELINE)[1]
    chan["seen"] = [entry["id"] for entry in entries]
    with saved() as data:
        for other in data["channels"].values():
            if other["channel_id"] == chan["channel_id"]:
                raise Problem(f"{other['name']} is already set up. Change it with: run --channels set \"{other['name']}\" …")
        key = slug(chan["name"])
        while key in data["channels"]:
            key += "-2"
        data["channels"][key] = chan
    print(f"Following {chan['name']}. New videos go to {folder_of(chan, settings)}, checked {interval_words(opt(chan, settings, 'every'))}.")
    status = schedule_state()
    if status != "on":
        print("The background check is off: turn it on with `run --channels schedule on`, or new videos only arrive when you run a check.")
    if args.latest:
        newest = [entry for entry in entries if entry["tab"] == "videos" and wanted(entry, chan)][: args.latest]
        newest.reverse()
        with one_run_at_a_time(quiet=False):
            results = fetch(newest, chan, settings)
            good, bad = record(key, results, counted_as_new=False)
            after_batch(settings, has_new_video(chan, settings, results))
        print(f"\nDownloaded {good} of its newest videos" + (f"; {bad} failed" if bad else "") + ".")
        return 1 if bad else 0
    print("Nothing old was downloaded. For older videos: run --channels videos / get.")
    return 0


def cmd_list(args, settings) -> int:
    with saved(write=False) as data:
        channels = list(data["channels"].values())
    if not channels:
        print("No channels are set up. Add one with: run --channels add <channel link or @name>")
        return 0
    print("\n\n".join(describe(chan, settings) for chan in sorted(channels, key=lambda c: c["name"].lower())))
    print(f"\nBackground check: {schedule_state()}")
    return 0


def cmd_set(args, settings) -> int:
    with saved() as data:
        key, chan = find(data, args.channel)
        before = set(tabs_of(chan, settings))
        said = apply_options(chan, args)
        if not said:
            raise Problem("Nothing to change. Give an option such as --every 2h, --folder PATH or --filename \"{date} {title}\".")
        added_tabs = [tab for tab in tabs_of(chan, settings) if tab not in before]
        address, summary = chan["address"], describe(chan, settings)
    for tab in added_tabs:  # what is there today is not "new"
        ids = [entry["id"] for entry in listing(address, tab, BASELINE)[1]]
        with saved() as data:
            now = data["channels"][key]
            now["seen"] += [video for video in ids if video not in now["seen"]]
    print("Changed: " + ", ".join(said) + ".")
    if "folder" in said or any(word.startswith("name") for word in said):
        print("Videos already downloaded stay where they are.")
    print(summary)
    return 0


def cmd_remove(args, settings) -> int:
    with saved() as data:
        key, chan = find(data, args.channel)
        del data["channels"][key]
    print(f"Stopped following {chan['name']}. Its downloaded videos stay in {folder_of(chan, settings)}.")
    return 0


def stagger_groups(data: dict, settings: dict) -> dict:
    """Keep stable groups of daily subscriptions, filling the smallest group on add.

    Store just the schedule alongside the subscription history. Removing a channel
    does not shift other channels; switching its interval removes it from the daily
    groups. Paused channels retain their assigned group until resumed.
    """
    daily = {key for key, chan in data["channels"].items()
             if parse_interval(opt(chan, settings, "every")) == 86400}
    schedule = data.setdefault("hourly_stagger", {})
    groups = schedule.setdefault("groups", {})
    for key, group in list(groups.items()):
        if key not in daily or not isinstance(group, int) or not 0 <= group < STAGGER_HOURS:
            del groups[key]
    counts = [0] * STAGGER_HOURS
    for group in groups.values():
        counts[group] += 1
    for key in sorted(daily - groups.keys()):
        group = min(range(STAGGER_HOURS), key=lambda i: (counts[i], i))
        groups[key] = group
        counts[group] += 1
    return schedule


def stagger_due(data: dict, settings: dict, now: float) -> List[str]:
    """Reserve at most one daily group per elapsed hour, even after sleep.

    Called under both the run lock and the saved-state lock. The cursor advances
    only when a group has been reserved, so skipped launchd wakes do not bunch
    together or permanently starve a particular group. Ordinary non-daily
    subscriptions retain their due interval.
    """
    schedule = stagger_groups(data, settings)
    group = None
    last_group_at = schedule.get("last_group_at")
    # First activation waits until the next top of hour, not the next quarter-hour.
    if (last_group_at is None and datetime.fromtimestamp(now).minute < 15) or (
            last_group_at is not None and now - last_group_at >= HOUR_SECONDS - 60):
        group = int(schedule.get("next_group", 0)) % STAGGER_HOURS
        schedule["next_group"] = (group + 1) % STAGGER_HOURS
        schedule["last_group_at"] = int(now)
    keys = []
    for key, chan in data["channels"].items():
        if chan.get("paused"):
            continue
        if key in schedule["groups"]:
            if group is not None and schedule["groups"][key] == group:
                keys.append(key)
        elif now - (chan.get("last_check") or 0) >= parse_interval(opt(chan, settings, "every")) - 60:
            keys.append(key)
    return keys


def retry_due(data: dict, excluded: List[str], now: float) -> Dict[str,List[str]]:
    candidates=[]
    for key,chan in data["channels"].items():
        if key in excluded or chan.get("paused"):
            continue
        got={x["id"] for x in chan["downloaded"]}
        for video in chan["failed"]:
            when=chan.get("retry_after",{}).get(video,0)
            if video not in got and VIDEO_ID.fullmatch(video) and when<=now:
                candidates.append((when,key,video))
    result={}
    for _,key,video in sorted(candidates)[:RETRY_LIMIT]:
        result.setdefault(key,[]).append(video)
    return result


def retry_channel(key: str, videos: List[str], settings: dict) -> Tuple[int,int,bool]:
    with saved(write=False) as data:
        chan=json.loads(json.dumps(data["channels"][key]))
    entries=fill_pick_metadata(chan,[{"id":v,"title":v,"tab":"videos"} for v in videos])
    results=fetch(entries,chan,settings)
    good,bad=record(key,results,counted_as_new=False)
    return good,bad,has_new_video(chan,settings,results)


def cmd_check(args, settings) -> int:
    if args.staggered and (args.channel or not args.due):
        raise Problem("The hourly schedule checks groups automatically. Use check [channel] for a manual check.")
    # Select due work *after* acquiring the download lock, so a wake during a
    # manual run cannot reserve a group or select stale state.
    with one_run_at_a_time(quiet=args.due):
        with saved(write=args.staggered) as data:
            if args.staggered:
                keys = stagger_due(data, settings, time.time())
            elif args.channel:
                keys = [find(data, args.channel)[0]]
            else:
                keys = [k for k, c in data["channels"].items() if not c.get("paused")]
            if args.due and not args.staggered:
                now = time.time()
                keys = [k for k in keys if now - (data["channels"][k].get("last_check") or 0)
                        >= parse_interval(opt(data["channels"][k], settings, "every")) - 60]
            retries=retry_due(data,keys,time.time()) if args.staggered else {}
            names = {k: data["channels"][k]["name"] for k in [*keys,*retries]}
            plan = [(key, discovery_signature(data["channels"][key], settings)) for key in keys]
        if not keys and not retries:
            if not args.due:
                print("No channels to check.")
            return 0
        total_good = total_bad = 0
        changed = False
        with prefetched_channels(plan) as discoveries:
            for key, prefetched in discoveries:
                try:
                    good, bad, channel_changed = check_channel(
                        key, settings, automatic=args.due, prefetched=prefetched, allow_paused=bool(args.channel))
                except Problem as problem:
                    print(f"✗ {names[key]}: {problem}")
                    note(f"{names[key]}: {problem}")
                    total_bad += 1
                    continue
                total_good, total_bad = total_good + good, total_bad + bad
                changed = changed or channel_changed
                if not args.due or good or bad:
                    print(f"{names[key]}: " + (f"{good} new video(s) downloaded" if good else "nothing new")
                          + (f", {bad} failed (will be tried again)" if bad else ""), flush=True)
        for key,videos in retries.items():
            try:
                good,bad,channel_changed=retry_channel(key,videos,settings)
            except Problem as problem:
                note(f"{names[key]}: retry postponed: {problem}")
                total_bad+=1
                continue
            total_good+=good
            total_bad+=bad
            changed=changed or channel_changed
            print(f"{names[key]}: retry {good} succeeded, {bad} pending",flush=True)
        after_batch(settings, changed)
        return 1 if total_bad else 0


def when(entry: dict) -> str:
    return datetime.fromtimestamp(entry["timestamp"], timezone.utc).strftime("%Y-%m-%d") if entry.get("timestamp") else "          "


def length(entry: dict) -> str:
    seconds = int(entry.get("duration") or 0)
    if not seconds:
        return ""
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def day(text: str) -> float:
    try:
        return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        raise Problem(f"Write dates as year-month-day, like 2026-03-01 (got “{text}”).")


def choose(entries: List[dict], args) -> List[dict]:
    """The videos a videos/get command means, newest first. Numbers count from the newest (1)."""
    chosen, by_id = [], {entry["id"]: entry for entry in entries}
    for pick in getattr(args, "picks", None) or []:
        span = re.fullmatch(r"(\d+)(?:-(\d+))?", pick)
        if span and not VIDEO_ID.match(pick):
            first, last = int(span.group(1)), int(span.group(2) or span.group(1))
            if not 1 <= first <= last <= len(entries):
                raise Problem(f"There is no video number {pick}; the list has {len(entries)}.")
            chosen += entries[first - 1:last]
            continue
        video = pick
        if "/" in pick or "." in pick:
            parsed = urlparse(pick if "://" in pick else "https://" + pick)
            parts = [part for part in parsed.path.split("/") if part]
            video = (parse_qs(parsed.query).get("v") or [parts[-1] if parts else ""])[0]
        if not VIDEO_ID.match(video):
            raise Problem(f"“{pick}” is not a number, a range like 3-7, a video ID or a video link.")
        chosen.append(by_id.get(video) or {"id": video, "title": video, "tab": "videos"})
    filtered = entries
    if args.search:
        words = args.search.lower().split()
        filtered = [e for e in filtered if all(word in e["title"].lower() for word in words)]
    if args.since:
        filtered = [e for e in filtered if e.get("timestamp") and e["timestamp"] >= day(args.since)]
    if args.until:
        filtered = [e for e in filtered if e.get("timestamp") and e["timestamp"] < day(args.until) + 86400]
    if args.latest:
        chosen += filtered[: args.latest]  # the newest N (of those that fit the search and dates, if any)
    elif args.search or args.since or args.until or getattr(args, "all", False):
        chosen += filtered
    unique, had = [], set()
    for entry in chosen:
        if entry["id"] not in had:
            had.add(entry["id"])
            unique.append(entry)
    place = {entry["id"]: number for number, entry in enumerate(entries)}
    return sorted(unique, key=lambda entry: place.get(entry["id"], -1))  # newest first, whatever order they were named in


def entries_for(chan: dict, args) -> List[dict]:
    tab = "shorts" if args.shorts else "live" if args.live else "videos"
    numbers = [int(n) for pick in getattr(args, "picks", None) or [] for n in re.findall(r"\d+", pick)
               if re.fullmatch(r"\d+(?:-\d+)?", pick)]
    whole = args.search or args.since or args.until or getattr(args, "all", False)
    limit = None if whole else max(numbers + [args.latest or 0, getattr(args, "limit", 0) or 0]) or None
    if limit is None and not whole and not numbers:
        limit = 1  # only IDs or links were given: one quick look is enough to confirm the channel answers
    return listing(chan["address"], tab, limit)[1]


def cmd_videos(args, settings) -> int:
    with saved(write=False) as data:
        _, chan = find(data, args.channel)
    if not (args.search or args.since or args.until or args.all or args.latest):
        args.limit = args.limit or 30
    entries = entries_for(chan, args)
    shown = choose(entries, args) if (args.search or args.since or args.until or args.latest) else entries
    got = {item["id"] for item in chan["downloaded"]}
    position = {entry["id"]: number for number, entry in enumerate(entries, 1)}
    print(f"{chan['name']}: {len(shown)} video(s), newest first. Dates are YouTube's rough ones (“3 weeks ago”).")
    for entry in shown:
        print(f"{position[entry['id']]:5d}. {when(entry)}  {length(entry):>8}  {entry['title']}  [{entry['id']}]"
              + ("  ✓ downloaded" if entry["id"] in got else ""))
    if not shown:
        print("  (none)")
    return 0


def fill_pick_metadata(chan: dict, entries: List[dict]) -> List[dict]:
    """Fill exact-ID picks from recent channel uploads, including Shorts.

    The initial listing only needs one entry for exact IDs. Search a bounded
    recent window when title metadata is missing; a listing failure must not
    prevent an explicitly requested ID from being downloaded.
    """
    missing = {entry["id"] for entry in entries if entry["title"] == entry["id"]}
    if not missing:
        return entries
    found = {}
    for tab in ("videos", "shorts", "live"):
        try:
            _, listed = listing(chan["address"], tab, BASELINE)
        except Problem:
            continue
        for entry in listed:
            if entry["id"] in missing:
                found[entry["id"]] = entry
                missing.remove(entry["id"])
        if not missing:
            break
    return [found.get(entry["id"], entry) for entry in entries]


def cmd_get(args, settings) -> int:
    with saved(write=False) as data:
        key, chan = find(data, args.channel)
    if not (args.picks or args.search or args.since or args.until or args.all or args.latest):
        raise Problem("Say which videos: numbers from `run --channels videos` (3, 5-8), video IDs or links, "
                      "--latest N, --search TEXT, --since DATE, --until DATE or --all.")
    chosen = fill_pick_metadata(chan, choose(entries_for(chan, args), args))
    got = {item["id"] for item in chan["downloaded"]}
    todo = [entry for entry in chosen if args.again or entry["id"] not in got]
    todo.reverse()  # oldest first
    print(f"{chan['name']}: {len(chosen)} video(s) chosen" + (f", {len(chosen) - len(todo)} already downloaded" if len(todo) < len(chosen) else "") + ".")
    for entry in todo:
        print(f"  {when(entry)}  {length(entry):>8}  {entry['title']}  [{entry['id']}]")
    if args.list or not todo:
        return 0
    with one_run_at_a_time(quiet=False):
        results = fetch(todo, chan, settings)
        good, bad = record(key, results, counted_as_new=False)
        after_batch(settings, has_new_video(chan, settings, results))
    print(f"\nDone: {good} of {len(todo)} downloaded to {folder_of(chan, settings)}" + (f"; {bad} failed" if bad else "") + ".")
    return 1 if bad else 0


def failure_rows(data: dict, threshold: int) -> List[dict]:
    rows=[]
    for key,chan in data["channels"].items():
        got={x["id"] for x in chan["downloaded"]}
        for video,tries in chan["failed"].items():
            if tries<threshold or video in got:
                continue
            detail=chan.get("failure_details",{}).get(video,{})
            rows.append({"channel_key":key,"channel":chan["name"],"video_id":video,"title":detail.get("title",video),
                         "attempts":tries,"reason":detail.get("reason","Previous failure reason was not recorded"),
                         "last_failed":detail.get("last"),"retry_after":chan.get("retry_after",{}).get(video)})
    return sorted(rows,key=lambda r:(r["channel"].casefold(),r["title"].casefold(),r["video_id"]))


def cmd_failures(args, settings) -> int:
    with saved(write=False) as data:
        rows=failure_rows(data,args.threshold)
    if args.json:
        print(json.dumps(rows,ensure_ascii=False))
    else:
        for row in rows:
            print(f"{row['channel']}: {row['title']} [{row['video_id']}] — {row['attempts']} failed; {row['reason']}")
        print(f"{len(rows)} pending video(s) with at least {args.threshold} failed attempt(s).")
    return 0


def cmd_skip_failed(args, settings) -> int:
    if not all(VIDEO_ID.fullmatch(video) for video in args.ids):
        raise Problem("Give the exact video IDs from failures.")
    with contextlib.ExitStack() as stack:
        if args.confirm:
            stack.enter_context(one_run_at_a_time(quiet=False))
        data=stack.enter_context(saved(write=args.confirm))
        key,chan=find(data,args.channel)
        pending=[v for v in dict.fromkeys(args.ids) if v in chan["failed"]]
        if args.confirm:
            for video in pending:
                detail=chan.get("failure_details",{}).pop(video,{})
                count=chan["failed"].pop(video)
                chan.get("retry_after",{}).pop(video,None)
                chan.setdefault("skipped_failed",{})[video]={"title":detail.get("title",video),"reason":detail.get("reason"),"attempts":count,"at":int(time.time())}
                if video not in chan["seen"]:
                    chan["seen"].append(video)
                note(f"{chan['name']}: person skipped failed video {video}")
        print(f"{chan['name']}: {'skipped' if args.confirm else 'would skip'} {len(pending)} pending video(s). Existing files are untouched.")
        if not args.confirm:
            print("Nothing changed; use --confirm only for the approved exact IDs.")
    return 0


def cmd_log(args, settings) -> int:
    path = runtime_dir() / "channels.log"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    print("\n".join(lines[-args.lines:]) if lines else "Nothing has been downloaded by a check yet.")
    return 0


def cmd_health_card(args, settings) -> int:
    import channel_health
    try:
        status = channel_health.collect(sys.modules[__name__], settings)
        path = channel_health.save_png(channel_health.render_svg(status),
                                       args.output or BASE / ".runtime/reports/video-health.png")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise Problem(f"Could not create the Video health card: {type(error).__name__}. Check local status and the bundled SVG renderer.") from None
    print(json.dumps({"image": str(path), "report": status}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- the background check (launchd)

def agent_file() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def schedule_state() -> str:
    if os.environ.get("VIDEO_CHANNELS_FILE"):
        return "off (test list)"
    if not agent_file().exists():
        return "off"
    loaded = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LABEL}"], capture_output=True, text=True)
    return "on" if loaded.returncode == 0 else "installed but not running (run: run --channels schedule on)"


def cmd_schedule(args, settings) -> int:
    domain, path = f"gui/{os.getuid()}", agent_file()
    if args.staggered is not None and args.action != "on":
        raise Problem("Use --staggered or --no-staggered with schedule on.")
    if args.action == "status":
        print(f"Background check: {schedule_state()}")
        if path.exists():
            with path.open("rb") as handle:
                plist = plistlib.load(handle)
            if "--staggered" in plist.get("ProgramArguments", []):
                print("  Daily subscriptions are spread over 24 hourly groups; only one group can run per hour.")
                print("  Other intervals are checked every 15 minutes as before.")
                with saved(write=False) as data:
                    schedule = stagger_groups(data, settings)
                    counts = [sum(group == i for group in schedule["groups"].values()) for i in range(STAGGER_HOURS)]
                    print(f"  {sum(counts)} daily subscriptions, {min(counts)}–{max(counts)} in each group.")
            elif "StartCalendarInterval" in plist:
                print(f"  Calendar trigger: {plist['StartCalendarInterval']}")
            else:
                print(f"  It wakes every {plist.get('StartInterval', TICK) // 60} minutes and looks only at channels whose own interval has passed.")
            print(f"  Its output: {Path.home() / 'Library/Logs/video-skill-channels.log'}")
        return 0
    if args.action == "on" and args.staggered is not None:
        local = local_settings_file()
        data = json.loads(local.read_text(encoding="utf-8")) if local.exists() else {}
        data.setdefault("channels", {})["hourly_stagger"] = args.staggered
        temp = local.with_name(local.name + ".tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp.replace(local)
        settings["channels"]["hourly_stagger"] = args.staggered
    staggered = bool(settings["channels"].get("hourly_stagger"))
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    if args.action == "off":
        path.unlink(missing_ok=True)
        print("Background check is off. Channels are kept; `run --channels check` still looks when you ask.")
        return 0
    python = BASE / ".runtime/env/bin/python3"
    plist = {
        "Label": LABEL,
        "ProgramArguments": [str(python.resolve() if python.exists() else Path(sys.executable).resolve()), "-B",
                             str(Path(__file__).resolve()), "check", "--due"] + (["--staggered"] if staggered else []),
        "EnvironmentVariables": {"PATH": f"{BASE / '.runtime/env/bin'}:/usr/bin:/bin:/usr/sbin:/sbin",
                                 "TMPDIR": str(runtime_dir() / "tmp"), "XDG_CACHE_HOME": str(runtime_dir() / "cache"),
                                 "PYTHONDONTWRITEBYTECODE": "1"},
        **({"StartCalendarInterval": [{"Minute": minute} for minute in range(0, 60, 15)]}
           if staggered else {"StartInterval": TICK}),
        # Do not immediately start a download just because hourly scheduling was restored.
        "RunAtLoad": not staggered,
        "ProcessType": "Background",
        "StandardOutPath": str(Path.home() / "Library/Logs/video-skill-channels.log"),
        "StandardErrorPath": str(Path.home() / "Library/Logs/video-skill-channels.log"),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        plistlib.dump(plist, handle)
    started = subprocess.run(["launchctl", "bootstrap", domain, str(path)], capture_output=True, text=True)
    if started.returncode != 0:
        raise Problem(f"macOS would not start the background check: {started.stderr.strip() or started.stdout.strip()}")
    if staggered:
        print("Background check is on: daily subscriptions are spread across 24 hourly groups. Other intervals are checked every 15 minutes.")
    else:
        print(f"Background check is on: it wakes every {TICK // 60} minutes while this Mac is awake and downloads "
              "new videos from each channel at that channel's own interval.")
    return 0


# ---------------------------------------------------------------- command line

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="run --channels", description="Follow YouTube channels: new videos are downloaded by themselves.")
    for flag in ("--js-runtimes", "--auto-cookies"):  # given by the launcher; the settings are read here instead
        parser.add_argument(flag, help=argparse.SUPPRESS)
    parser.add_argument("--h264", action="store_true", help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)

    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--folder")
    options.add_argument("--filename")
    options.add_argument("--every")
    options.add_argument("--quality", choices=QUALITIES)
    for field in ("shorts", "live", "audio"):
        options.add_argument(f"--{field}", action=argparse.BooleanOptionalAction, default=None)
    own = argparse.ArgumentParser(add_help=False)
    own.add_argument("--name")
    own.add_argument("--match")
    own.add_argument("--skip")
    own.add_argument("--pause", dest="pause", action="store_true", default=None)
    own.add_argument("--resume", dest="pause", action="store_false")

    picking = argparse.ArgumentParser(add_help=False)
    picking.add_argument("--latest", type=int)
    picking.add_argument("--search")
    picking.add_argument("--since")
    picking.add_argument("--until")
    picking.add_argument("--all", action="store_true")
    picking.add_argument("--shorts", action="store_true")
    picking.add_argument("--live", action="store_true")

    defaults = commands.add_parser("defaults", parents=[options])
    defaults.add_argument("--parent")
    defaults.add_argument("--standard", action="store_true", help="keep every standard choice")
    add = commands.add_parser("add", parents=[options, own])
    add.add_argument("channel")
    add.add_argument("--latest", type=int, help="also download its newest N videos now")
    commands.add_parser("list")
    commands.add_parser("sidecars").add_argument("channel", nargs="?")
    change = commands.add_parser("set", parents=[options, own])
    change.add_argument("channel")
    change.add_argument("--default", action="append", choices=FIELDS, help="give this choice back to the defaults")
    commands.add_parser("remove").add_argument("channel")
    check = commands.add_parser("check")
    check.add_argument("channel", nargs="?")
    check.add_argument("--due", action="store_true")
    check.add_argument("--staggered", action="store_true", help=argparse.SUPPRESS)
    videos = commands.add_parser("videos", parents=[picking])
    videos.add_argument("channel")
    videos.add_argument("--limit", type=int)
    get = commands.add_parser("get", parents=[picking])
    get.add_argument("channel")
    get.add_argument("picks", nargs="*")
    get.add_argument("--list", action="store_true", help="only show what would be downloaded")
    get.add_argument("--again", action="store_true", help="download even if it was downloaded before")
    schedule = commands.add_parser("schedule")
    schedule.add_argument("action", choices=("on", "off", "status"))
    schedule.add_argument("--staggered", action=argparse.BooleanOptionalAction, default=None,
                          help="with on: distribute daily subscriptions over 24 hourly groups")
    commands.add_parser("log").add_argument("--lines", type=int, default=30)
    health = commands.add_parser("health-card", help="render a read-only PNG health report")
    health.add_argument("--output", type=Path, help="PNG file location (default: .runtime/reports/video-health.png)")
    failures=commands.add_parser("failures")
    failures.add_argument("--threshold",type=int,default=REPORT_FAILURES)
    failures.add_argument("--json",action="store_true")
    skip=commands.add_parser("skip-failed")
    skip.add_argument("channel")
    skip.add_argument("ids",nargs="+")
    skip.add_argument("--confirm",action="store_true")
    return parser


COMMANDS = {"sidecars": cmd_sidecars, "defaults": cmd_defaults, "add": cmd_add, "list": cmd_list, "set": cmd_set, "remove": cmd_remove, "check": cmd_check,
            "videos": cmd_videos, "get": cmd_get, "schedule": cmd_schedule, "log": cmd_log, "failures": cmd_failures, "skip-failed": cmd_skip_failed, "health-card": cmd_health_card}


def main(argv: List[str]) -> int:
    args = build_parser().parse_args(argv)
    use_runtime()
    try:
        return COMMANDS[args.command](args, load_settings())
    except Problem as problem:
        print(f"✗ {problem}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
