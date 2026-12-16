#!/usr/bin/env python3
"""
Reddit photos and slideshows (Dave, 2026-12-16).

yt-dlp only downloads video. For a Reddit post that is a photo or a slideshow
(gallery), this reads the post's data from Reddit with the browser sign-in and
saves every photo at full size from i.redd.it, in the slideshow's order:

    Title.jpg                      single photo
    Title (1 of 9).jpg ...         slideshow
    Title [postid] (1 of 9).jpg    when a file of that name already exists

Animated slideshow items are saved as MP4 (GIF when no MP4 exists). Crossposts
are followed to the original post. Posts with a video, or a link elsewhere,
return None so the caller hands them to yt-dlp.
"""

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131 Safari/537.36")
REDDIT_URL = re.compile(r"^https?://(?:[a-z0-9-]+\.)?(?:reddit\.com|redd\.it)/", re.I)
POST_ID = re.compile(r"/(?:comments|gallery)/([a-z0-9]{4,10})(?:[/?#]|$)", re.I)
# i.redd.it serves JPEGs only as .jpeg (".jpg" is 404); files are still saved as .jpg.
IMAGE_EXT = {"image/jpeg": "jpeg", "image/jpg": "jpeg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def is_reddit(url: str) -> bool:
    return bool(REDDIT_URL.match(url))


def make_opener(browser: Optional[str]):
    handlers = []
    if browser:
        from yt_dlp.cookies import extract_cookies_from_browser
        handlers.append(urllib.request.HTTPCookieProcessor(extract_cookies_from_browser(browser)))
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = [("User-Agent", USER_AGENT)]
    return opener


class RateLimited(Exception):
    """Reddit answered 429 Too Many Requests even after waiting."""


def open_url(opener, request, timeout: int):
    """Open with Reddit's rate limit respected: wait (Retry-After, at most 60 s) and retry twice on 429."""
    for attempt in range(3):
        try:
            return opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            if attempt == 2:
                raise RateLimited("Reddit is limiting requests (429); try again in a few minutes") from error
            wait = min(int(error.headers.get("Retry-After") or 10 * (attempt + 1)), 60)
            print(f"  Reddit is limiting requests; waiting {wait} s...", flush=True)
            time.sleep(wait)


def post_id(url: str, opener) -> Optional[str]:
    found = POST_ID.search(urlparse(url).path + "/")
    if found:
        return found.group(1).lower()
    # Share links (/r/<sub>/s/<code>) and redd.it short links redirect to the post.
    host = (urlparse(url).hostname or "").lower()
    if host == "v.redd.it":
        return None
    with open_url(opener, urllib.request.Request(url, method="HEAD"), 20) as response:
        found = POST_ID.search(urlparse(response.geturl()).path + "/")
    return found.group(1).lower() if found else None


def fetch_post(pid: str, opener) -> dict:
    with open_url(opener, f"https://www.reddit.com/comments/{pid}/.json?raw_json=1", 30) as response:
        data = json.load(response)
    post = data[0]["data"]["children"][0]["data"]
    if not (post.get("is_gallery") or post.get("post_hint") == "image") and post.get("crosspost_parent_list"):
        return post["crosspost_parent_list"][0]
    return post


def photo_items(post: dict) -> Optional[List[str]]:
    """Full-size photo URLs in slideshow order, or None if the post is not a photo post."""
    items = photo_sources(post)
    return [primary for primary, _ in items] if items else None


def photo_sources(post: dict) -> Optional[List[tuple]]:
    """(full-size URL, fallback URL or None) per photo, in slideshow order."""
    if post.get("is_video"):
        return None
    if post.get("is_gallery") and post.get("gallery_data"):
        media = post.get("media_metadata") or {}
        urls = []
        for item in post["gallery_data"].get("items", []):
            meta = media.get(item.get("media_id"), {})
            if meta.get("status") != "valid":
                continue
            source = meta.get("s") or {}
            if meta.get("e") == "AnimatedImage":
                link, fallback = source.get("mp4") or source.get("gif"), source.get("gif")
            else:
                ext = IMAGE_EXT.get(meta.get("m", ""), "jpeg")
                link, fallback = f"https://i.redd.it/{item['media_id']}.{ext}", source.get("u")
            if link:
                urls.append((link, fallback if fallback != link else None))
        return urls or None
    link = post.get("url_overridden_by_dest") or post.get("url") or ""
    if post.get("post_hint") == "image" or re.match(r"^https://i\.redd\.it/[^/]+\.(?:jpe?g|png|gif|webp)$", link, re.I):
        images = (post.get("preview") or {}).get("images") or [{}]
        return [(link, (images[0].get("source") or {}).get("url"))]
    return None


def safe_name(title: str) -> str:
    from yt_dlp.utils import sanitize_filename
    title = re.sub(r"[\s.]+$", "", title.strip()) or "Reddit photo"
    return sanitize_filename(title)[:150].rstrip(" .")


def file_names(title: str, pid: str, links: List[str], folder: Path) -> List[Path]:
    def build(base: str) -> List[Path]:
        names = []
        for number, link in enumerate(links, 1):
            ext = Path(urlparse(link).path).suffix.lower() or ".jpg"
            ext = ".jpg" if ext == ".jpeg" else ext
            suffix = f" ({number} of {len(links)})" if len(links) > 1 else ""
            names.append(folder / f"{base}{suffix}{ext}")
        return names

    base = safe_name(title)
    names = build(base)
    if any(path.exists() for path in names):
        names = build(f"{base} [{pid}]")
    return names


def download(url: str, folder: Path, browser: Optional[str]) -> Optional[List[Path]]:
    """Save the post's photos; None when the post has no photos (video or link post)."""
    opener = make_opener(browser)
    pid = post_id(url, opener)
    if not pid:
        return None
    post = fetch_post(pid, opener)
    sources = photo_sources(post)
    if not sources:
        return None
    links = [primary for primary, _ in sources]
    folder.mkdir(parents=True, exist_ok=True)
    saved = []
    for (link, fallback), target in zip(sources, file_names(post.get("title", ""), pid, links, folder)):
        if target.exists():
            saved.append(target)
            continue
        partial = target.with_name(target.name + ".part")
        for attempt, address in enumerate([link, fallback]):
            if not address:
                continue
            try:
                with open_url(opener, urllib.request.Request(address), 60) as response, open(partial, "wb") as handle:
                    while chunk := response.read(1 << 20):
                        handle.write(chunk)
                break
            except urllib.error.HTTPError as error:
                partial.unlink(missing_ok=True)
                if error.code != 404 or attempt == 1 or not fallback:
                    raise
        partial.replace(target)
        saved.append(target)
        print(f"  Photo {len(saved)}/{len(links)}: {target.name}", flush=True)
    return saved
