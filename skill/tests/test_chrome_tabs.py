#!/usr/bin/env python3
"""Chrome tabs → YouTube video list (no Chrome or network needed)."""

import importlib.util
import io
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("chrome_tabs", Path(__file__).parents[1] / "scripts/chrome_tabs.py")
tabs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tabs)

ID = "jNQXAC9IVk0"
OTHER = "raeU4kOWz90"


class VideoList(unittest.TestCase):
    def test_link_shapes(self):
        for url in (
            f"https://www.youtube.com/watch?v={ID}",
            f"https://www.youtube.com/watch?v={ID}&list=PL123&index=4&t=42s",
            f"https://m.youtube.com/watch?feature=share&v={ID}",
            f"https://youtu.be/{ID}?si=abc&t=10",
            f"https://www.youtube.com/shorts/{ID}",
            f"https://www.youtube.com/live/{ID}?feature=shared",
        ):
            self.assertEqual(tabs.video_id(url), ID, url)

    def test_not_single_videos(self):
        for url in (
            "https://www.youtube.com/",
            "https://www.youtube.com/playlist?list=PL123",
            "https://www.youtube.com/@channel/videos",
            "https://www.youtube.com/results?search_query=x",
            "https://music.youtube.com/watch?v=" + ID,
            "https://www.youtube.com.evil.example/watch?v=" + ID,
            "https://vimeo.com/123456",
            "chrome://newtab/",
            "https://www.youtube.com/watch?v=short",
        ):
            self.assertIsNone(tabs.video_id(url), url)

    def test_reddit_and_redgifs_links(self):
        cases = {
            "https://www.reddit.com/r/aww/comments/90bu6w/heat_index/?utm_source=share": "https://www.reddit.com/r/aww/comments/90bu6w/",
            "https://old.reddit.com/r/aww/comments/90BU6W/": "https://www.reddit.com/r/aww/comments/90bu6w/",
            "https://www.reddit.com/user/someone/comments/nip71r/x/": "https://www.reddit.com/user/someone/comments/nip71r/",
            "https://www.reddit.com/comments/124pp33": "https://www.reddit.com/comments/124pp33/",
            "https://www.reddit.com/r/aww/s/AbC123xyz": "https://www.reddit.com/r/aww/s/AbC123xyz",
            "https://v.redd.it/abc123def": "https://v.redd.it/abc123def",
            "https://www.reddit.com/gallery/1aaaaa5": "https://www.reddit.com/comments/1aaaaa5/",
            "https://www.redgifs.com/watch/happybluefoxes?x=1": "https://www.redgifs.com/watch/happybluefoxes",
            "https://www.redgifs.com/ifr/happybluefoxes": "https://www.redgifs.com/watch/happybluefoxes",
        }
        for url, clean in cases.items():
            self.assertEqual(tabs.video_link(url)[2], clean, url)
        for url in ("https://www.reddit.com/", "https://www.reddit.com/r/aww/", "https://www.redgifs.com/browse?tags=x",
                    "https://www.redgifs.com/users/someone", "https://www.reddit.com.evil.example/r/a/comments/abc123/"):
            self.assertIsNone(tabs.video_link(url), url)
        mixed = ["https://www.reddit.com/r/aww/comments/90bu6w/a/", "https://old.reddit.com/r/aww/comments/90bu6w/",
                 f"https://youtu.be/{ID}", "https://www.redgifs.com/ifr/happybluefoxes"]
        self.assertEqual(len(tabs.tab_videos(mixed)), 3)

    def test_tiktok_links(self):
        cases = {
            "https://www.tiktok.com/@example_runner/video/7000000000000000001?is_from_webapp=1": "https://www.tiktok.com/@example_runner/video/7000000000000000001",
            "https://m.tiktok.com/@someone/video/7000000000000000005": "https://www.tiktok.com/@someone/video/7000000000000000005",
            "https://www.tiktok.com/embed/v2/7000000000000000005": "https://www.tiktok.com/embed/v2/7000000000000000005",
            "https://vm.tiktok.com/ZMabc123/": "https://vm.tiktok.com/ZMabc123",
            "https://www.tiktok.com/t/ZTabc123/": "https://www.tiktok.com/t/ZTabc123",
        }
        for url, clean in cases.items():
            self.assertEqual(tabs.video_link(url)[2], clean, url)
        for url in ("https://www.tiktok.com/", "https://www.tiktok.com/@someone", "https://www.tiktok.com/@someone/photo/7000000000000000005",
                    "https://www.tiktok.com/tag/cats"):
            self.assertIsNone(tabs.video_link(url), url)
        same = ["https://www.tiktok.com/@a/video/7000000000000000003", "https://www.tiktok.com/@a/video/7000000000000000003?x=1"]
        self.assertEqual(len(tabs.tab_videos(same)), 1)

    def test_instagram_links(self):
        cases = {
            "https://www.instagram.com/reels/AbCdEfGhIj1/": "https://www.instagram.com/reel/AbCdEfGhIj1/",
            "https://www.instagram.com/example_runner/reel/AbCdEfGh_I2/?igsh=x": "https://www.instagram.com/reel/AbCdEfGh_I2/",
            "https://www.instagram.com/reel/AbCdEfGh-I5": "https://www.instagram.com/reel/AbCdEfGh-I5/",
            "https://www.instagram.com/p/AbCdEfGhIj4/": "https://www.instagram.com/p/AbCdEfGhIj4/",
            "https://www.instagram.com/tv/AbCdEfGhIj4/": "https://www.instagram.com/reel/AbCdEfGhIj4/",
        }
        for url, clean in cases.items():
            self.assertEqual(tabs.video_link(url)[2], clean, url)
        for url in ("https://www.instagram.com/", "https://www.instagram.com/example_runner/reels/",
                    "https://www.instagram.com/example_runner/", "https://www.instagram.com/explore/tags/cats/",
                    "https://www.instagram.com/stories/someone/123/"):
            self.assertIsNone(tabs.video_link(url), url)
        same = ["https://www.instagram.com/reels/AbCdEfGhIj1/", "https://www.instagram.com/someone/reel/AbCdEfGhIj1/"]
        self.assertEqual(len(tabs.tab_videos(same)), 1)

    def test_x_links(self):
        cases = {
            "https://x.com/examplenews/status/1900000000000000001?s=20": "https://x.com/examplenews/status/1900000000000000001",
            "https://twitter.com/someone/status/1900000000000000002": "https://x.com/someone/status/1900000000000000002",
            "https://mobile.twitter.com/someone/status/1900000000000000002/video/1": "https://x.com/someone/status/1900000000000000002",
            "https://x.com/i/status/1900000000000000003": "https://x.com/i/status/1900000000000000003",
            "https://x.com/i/web/status/1900000000000000003": "https://x.com/i/status/1900000000000000003",
        }
        for url, clean in cases.items():
            self.assertEqual(tabs.video_link(url)[2], clean, url)
        for url in ("https://x.com/home", "https://x.com/examplenews", "https://x.com/search?q=cats",
                    "https://x.com/examplenews/status/notanumber"):
            self.assertIsNone(tabs.video_link(url), url)
        same = ["https://x.com/a/status/1900000000000000002?s=20", "https://twitter.com/a/status/1900000000000000002"]
        self.assertEqual(len(tabs.tab_videos(same)), 1)

    def test_xnxx_links(self):
        cases = {
            "https://www.xnxx.com/video-a11a111/some_title": "https://www.xnxx.com/video-a11a111/some_title",
            "https://xnxx.com/video-1aa11a11/other?x=1": "https://www.xnxx.com/video-1aa11a11/other",
            "https://www.xnxx.com/video-1aaa1111/": "https://www.xnxx.com/video-1aaa1111/",
        }
        for url, clean in cases.items():
            self.assertEqual(tabs.video_link(url)[2], clean, url)
        for url in ("https://www.xnxx.com/", "https://www.xnxx.com/todays-selection", "https://www.xnxx.com/search/cats"):
            self.assertIsNone(tabs.video_link(url), url)

    def test_pornhub_links(self):
        cases = {
            "https://www.pornhub.com/view_video.php?viewkey=600000000aaa1": "https://www.pornhub.com/view_video.php?viewkey=600000000aaa1",
            "https://de.pornhub.com/view_video.php?viewkey=600000000aaa2&t=30": "https://www.pornhub.com/view_video.php?viewkey=600000000aaa2",
            "https://www.pornhub.org/embed/600000000aaa3": "https://www.pornhub.com/view_video.php?viewkey=600000000aaa3",
        }
        for url, clean in cases.items():
            self.assertEqual(tabs.video_link(url)[2], clean, url)
        for url in ("https://www.pornhub.com/", "https://www.pornhub.com/categories", "https://www.pornhub.com/model/someone",
                    "https://www.pornhub.com/view_video.php"):
            self.assertIsNone(tabs.video_link(url), url)

    def test_xhamster_links(self):
        cases = {
            "https://xhamster.desi/videos/example-video-xhAAAA1": "https://xhamster.desi/videos/example-video-xhAAAA1",
            "https://xhamster.com/videos/some-title-xhAAAA2?ref=x": "https://xhamster.com/videos/some-title-xhAAAA2",
            "https://de.xhamster.com/movies/1509445/some_title.html": "https://de.xhamster.com/movies/1509445/some_title.html",
            "https://xhamster.com/xembed.php?video=1509445": "https://xhamster.com/xembed.php?video=1509445",
        }
        for url, clean in cases.items():
            self.assertEqual(tabs.video_link(url)[2], clean, url)
        for url in ("https://xhamster.desi/best/daily", "https://xhamster.desi/", "https://xhamster.com/creators/someone",
                    "https://xhamster.com/categories/x"):
            self.assertIsNone(tabs.video_link(url), url)
        same = ["https://xhamster.desi/videos/a-xhAAAA1", "https://xhamster.com/videos/a-xhAAAA1"]
        self.assertEqual(len(tabs.tab_videos(same)), 1)

    def test_order_kept_duplicates_dropped(self):
        urls = [f"https://youtu.be/{OTHER}", "https://example.com", f"https://www.youtube.com/watch?v={ID}",
                f"https://www.youtube.com/watch?v={OTHER}&t=5"]
        self.assertEqual(tabs.youtube_videos(urls), [
            f"https://www.youtube.com/watch?v={OTHER}", f"https://www.youtube.com/watch?v={ID}"])

    def test_list_only_downloads_nothing(self):
        with patch.object(tabs, "chrome_tab_urls", return_value=[f"https://youtu.be/{ID}"]), \
                patch.object(tabs.subprocess, "run") as run, redirect_stdout(io.StringIO()):
            self.assertEqual(tabs.main(["--list"]), 0)
        run.assert_not_called()

    def test_each_video_downloaded_with_options(self):
        urls = [f"https://youtu.be/{ID}", f"https://youtu.be/{OTHER}"]
        outcomes = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)]
        with patch.object(tabs, "chrome_tab_urls", return_value=urls), \
                patch.object(tabs.subprocess, "run", side_effect=outcomes) as run, \
                redirect_stdout(io.StringIO()) as out:
            code = tabs.main(["--h264", "--quality", "720p"])
        self.assertEqual(code, 1)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0][3:],
                         [f"https://www.youtube.com/watch?v={ID}", "--h264", "--quality", "720p", "--no-convert"])
        self.assertIn("1 of 2 downloaded", out.getvalue())

    def test_all_downloads_finish_before_any_conversion(self):
        urls = [f"https://youtu.be/{ID}", f"https://youtu.be/{OTHER}"]
        events = []

        def fake_download(cmd, env):
            url = cmd[3]
            events.append(("download", url))
            with open(env["VIDEO_RESULT_FILE"], "a", encoding="utf-8") as handle:
                handle.write(f"/tmp/{url[-11:]}.webm\n")
            return subprocess.CompletedProcess(cmd, 0)

        class FakeDownloader:
            @staticmethod
            def needs_h264(path):
                return path.name.startswith(ID)

            @staticmethod
            def ensure_h264(path):
                events.append(("convert", path.name))
                return path.with_suffix(".mp4")

        with patch.object(tabs, "chrome_tab_urls", return_value=urls), \
                patch.object(tabs.subprocess, "run", side_effect=fake_download), \
                patch.object(tabs, "load_downloader", return_value=FakeDownloader), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(tabs.main(["--h264"]), 0)
        # Both downloads first; then only the file that needs it is converted.
        self.assertEqual(events, [("download", f"https://www.youtube.com/watch?v={ID}"),
                                  ("download", f"https://www.youtube.com/watch?v={OTHER}"),
                                  ("convert", f"{ID}.webm")])

    def test_single_video_converts_in_place(self):
        with patch.object(tabs, "chrome_tab_urls", return_value=[f"https://youtu.be/{ID}"]), \
                patch.object(tabs.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run, \
                redirect_stdout(io.StringIO()):
            tabs.main(["--h264"])
        self.assertNotIn("--no-convert", run.call_args.args[0])

    def test_permission_refused_explained(self):
        refused = subprocess.CompletedProcess([], 1, "", "execution error: Not authorised to send Apple events to Google Chrome. (-1743)")
        with patch.object(tabs.subprocess, "run", return_value=refused):
            with self.assertRaises(RuntimeError) as caught:
                tabs.chrome_tab_urls()
        self.assertIn("Automation", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
