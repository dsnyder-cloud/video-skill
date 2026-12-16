#!/usr/bin/env python3
"""Reddit photo posts and slideshows (no network)."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
SPEC = importlib.util.spec_from_file_location("reddit_photos", Path(__file__).parents[1] / "scripts/reddit_photos.py")
photos = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(photos)

GALLERY = {
    "is_gallery": True, "title": "Holiday photos.",
    "gallery_data": {"items": [{"media_id": "bbb"}, {"media_id": "aaa"}, {"media_id": "gone"}, {"media_id": "anim"}]},
    "media_metadata": {
        "aaa": {"status": "valid", "e": "Image", "m": "image/png", "s": {"u": "https://preview.redd.it/aaa.png?sig"}},
        "bbb": {"status": "valid", "e": "Image", "m": "image/jpeg", "s": {"u": "https://preview.redd.it/bbb.jpg?sig"}},
        "gone": {"status": "failed"},
        "anim": {"status": "valid", "e": "AnimatedImage", "m": "image/gif",
                 "s": {"gif": "https://i.redd.it/anim.gif", "mp4": "https://preview.redd.it/anim.gif?format=mp4&s=x"}},
    },
}


class PhotoPosts(unittest.TestCase):
    def test_gallery_in_slideshow_order_full_size(self):
        self.assertEqual(photos.photo_items(GALLERY), [
            "https://i.redd.it/bbb.jpeg", "https://i.redd.it/aaa.png", "https://preview.redd.it/anim.gif?format=mp4&s=x"])
        self.assertEqual(photos.photo_sources(GALLERY)[0], ("https://i.redd.it/bbb.jpeg", "https://preview.redd.it/bbb.jpg?sig"))

    def test_single_photo(self):
        post = {"post_hint": "image", "url_overridden_by_dest": "https://i.redd.it/examplephoto1.jpeg"}
        self.assertEqual(photos.photo_items(post), ["https://i.redd.it/examplephoto1.jpeg"])

    def test_not_photo_posts(self):
        self.assertIsNone(photos.photo_items({"is_video": True, "post_hint": "hosted:video"}))
        self.assertIsNone(photos.photo_items({"post_hint": "link", "url": "https://www.redgifs.com/watch/abc"}))
        self.assertIsNone(photos.photo_items({"post_hint": "self", "url": "https://www.reddit.com/r/x/comments/abc/"}))

    def test_names_and_clash(self):
        links = ["https://i.redd.it/bbb.jpg", "https://i.redd.it/aaa.jpeg"]
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            names = photos.file_names("Holiday photos.", "1aaaaa5", links, folder)
            self.assertEqual([n.name for n in names], ["Holiday photos (1 of 2).jpg", "Holiday photos (2 of 2).jpg"])
            names[0].write_bytes(b"x")
            again = photos.file_names("Holiday photos.", "1aaaaa5", links, folder)
            self.assertEqual(again[0].name, "Holiday photos [1aaaaa5] (1 of 2).jpg")
            self.assertEqual(photos.file_names("One", "abc", links[:1], folder)[0].name, "One.jpg")

    def test_post_ids(self):
        for url in ("https://www.reddit.com/r/x/comments/1aaaaa5/holiday_photos/", "https://www.reddit.com/gallery/1aaaaa5"):
            self.assertEqual(photos.post_id(url, None), "1aaaaa5")
        self.assertTrue(photos.is_reddit("https://old.reddit.com/r/x/"))
        self.assertFalse(photos.is_reddit("https://www.redgifs.com/watch/x"))


if __name__ == "__main__":
    unittest.main()
