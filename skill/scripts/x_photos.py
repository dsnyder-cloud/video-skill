#!/usr/bin/env python3
"""
X (Twitter) photos (Dave, 2026-12-16).

yt-dlp downloads the videos in an X post but skips its photos. This reads the
post through yt-dlp's own X reader (guest access; the browser sign-in only if
X refuses) and saves every photo at full size (pbs.twimg.com ...?name=orig),
in the post's order:

    Author - post text.jpg              one photo
    Author - post text (1 of 4).jpg     several
    ... [postid] (1 of 4).jpg           when a file of that name already exists

download() returns (saved photos, whether the post also has a video or GIF),
so the caller still hands videos to yt-dlp. Quoted posts are not followed.
"""

import re
import urllib.request
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urlparse

import reddit_photos

X_STATUS = re.compile(
    r"^https?://(?:(?:www|mobile)\.)?(?:x|twitter)\.com/(?:[^/?#]+/status(?:es)?|i/(?:web/)?status)/(\d+)", re.I)
LINK = re.compile(r"\s*https?://t\.co/\S+")


def status_id(url: str) -> Optional[str]:
    found = X_STATUS.match(url)
    return found.group(1) if found else None


def read_status(twid: str, browser: Optional[str]) -> dict:
    from yt_dlp import YoutubeDL
    options = {"quiet": True, "no_warnings": True}
    if browser:
        options["cookiesfrombrowser"] = (browser,)
    with YoutubeDL(options) as ydl:
        reader = ydl.get_info_extractor("Twitter")
        reader.initialize()
        return reader._extract_status(twid)


def photo_links(status: dict) -> Tuple[List[str], bool]:
    """Full-size photo URLs in order, and whether the post has a video/GIF too."""
    media = (status.get("extended_entities") or {}).get("media") or []
    photos, has_video = [], False
    for item in media:
        if item.get("type") != "photo":
            has_video = True
            continue
        source = item.get("media_url_https") or item.get("media_url") or ""
        found = re.match(r"^(https://pbs\.twimg\.com/media/[^.?/]+)\.(\w+)", source)
        if found:
            photos.append(f"{found.group(1)}.{found.group(2)}?name=orig")
        elif source:
            photos.append(source)
    return photos, has_video


def title(status: dict) -> str:
    name = (status.get("user") or {}).get("name") or (status.get("user") or {}).get("screen_name") or "X"
    text = LINK.sub("", status.get("full_text") or status.get("text") or "").strip()
    first = text.splitlines()[0].strip() if text else ""
    if len(first) > 80:
        first = first[:80].rsplit(" ", 1)[0]
    return f"{name} - {first}" if first else f"{name} photo"


def download(url: str, folder: Path, browser: Optional[str]) -> Optional[Tuple[List[Path], bool]]:
    """Save the post's photos. None if the URL is not an X post or it has no photos."""
    twid = status_id(url)
    if not twid:
        return None
    try:
        status = read_status(twid, None)
    except Exception:
        if not browser:
            raise
        status = read_status(twid, browser)  # protected or age-restricted posts need the sign-in
    links, has_video = photo_links(status)
    if not links:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", reddit_photos.USER_AGENT)]
    saved = []
    for link, target in zip(links, reddit_photos.file_names(title(status), twid, links, folder)):
        if not target.exists():
            partial = target.with_name(target.name + ".part")
            with opener.open(link, timeout=60) as response, open(partial, "wb") as handle:
                while chunk := response.read(1 << 20):
                    handle.write(chunk)
            partial.replace(target)
            print(f"  Photo {len(saved) + 1}/{len(links)}: {target.name}", flush=True)
        saved.append(target)
    return saved, has_video
