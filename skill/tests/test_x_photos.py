#!/usr/bin/env python3
"""X photos (no network)."""

import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
SPEC = importlib.util.spec_from_file_location("x_photos", Path(__file__).parents[1] / "scripts/x_photos.py")
x = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(x)


class XPhotos(unittest.TestCase):
    def test_status_ids(self):
        for url in ("https://x.com/TheEllenShow/status/440322224407314432?s=20", "https://twitter.com/a/status/440322224407314432/photo/1",
                    "https://mobile.twitter.com/a/statuses/440322224407314432", "https://x.com/i/web/status/440322224407314432"):
            self.assertEqual(x.status_id(url), "440322224407314432", url)
        for url in ("https://x.com/home", "https://x.com/TheEllenShow", "https://www.reddit.com/r/x/comments/abc/"):
            self.assertIsNone(x.status_id(url), url)

    def test_full_size_links_in_order_and_video_flag(self):
        status = {"extended_entities": {"media": [
            {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/BBB.jpg"},
            {"type": "video", "media_url_https": "https://pbs.twimg.com/amplify_video_thumb/1/img/t.jpg"},
            {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/AAA.png"},
        ]}}
        self.assertEqual(x.photo_links(status), (
            ["https://pbs.twimg.com/media/BBB.jpg?name=orig", "https://pbs.twimg.com/media/AAA.png?name=orig"], True))
        self.assertEqual(x.photo_links({}), ([], False))

    def test_title(self):
        status = {"user": {"name": "Ellen", "screen_name": "TheEllenShow"},
                  "full_text": "If only Bradley's arm was longer. Best photo ever. #oscars http://t.co/C9U5NOtGap"}
        self.assertEqual(x.title(status), "Ellen - If only Bradley's arm was longer. Best photo ever. #oscars")
        self.assertEqual(x.title({"user": {"name": "A"}, "full_text": "https://t.co/abc"}), "A photo")
        long = {"user": {"name": "A"}, "full_text": "word " * 40}
        self.assertLessEqual(len(x.title(long)), 85)


if __name__ == "__main__":
    unittest.main()
