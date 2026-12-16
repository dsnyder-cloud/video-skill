#!/usr/bin/env python3
"""Synthetic route controls; live media acceptance is performed separately."""

import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "download_video", Path(__file__).parents[1] / "scripts/download_video.py"
)
downloader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(downloader)


def result(code=0, text=""):
    return subprocess.CompletedProcess([], code, text, "")


TOKEN = (
    "WARNING: mweb client https formats require a GVS PO Token which was not provided.\n"
    "ERROR: Requested format is not available"
)

# Shape emitted by yt-dlp's skipped-format diagnostic, with synthetic identity.
SKIPPED_TOKEN_WARNING = (
    "WARNING: [youtube] VIDEO_ID: mweb client https formats require a GVS "
    "PO Token which was not provided. They will be skipped as they may "
    "yield HTTP Error 403."
)


class DownloadRoutes(unittest.TestCase):
    def invoke(self, outcomes=None, **kwargs):
        with tempfile.TemporaryDirectory() as root, \
                patch.object(downloader.subprocess, "run", return_value=result()) as base, \
                patch.object(downloader, "run_yt_dlp", side_effect=outcomes or [result()]) as run, \
                patch.object(downloader, "ensure_po_token_provider", return_value="bgutil") as provider, \
                patch.object(downloader, "print_video_info", return_value=0) as info, \
                patch.object(downloader, "get_proxy_settings", return_value=(None, None)), \
                redirect_stdout(io.StringIO()):
            code = downloader.download_video("https://youtu.be/VIDEO_ID", output_dir=root, **kwargs)
            return code, [call.args[0] for call in run.call_args_list], provider.call_count, info.call_args

    def run_with_files(self, names, **kwargs):
        events = []
        with tempfile.TemporaryDirectory() as root:
            def fake_run(cmd, hide_cookie_logs=False):
                for name in names:
                    (Path(root) / name).write_bytes(b"x")
                events.append("download")
                return result()

            def fake_convert(path):
                events.append(("convert", path.name))
                return path

            record = Path(root) / "record.txt"
            with patch.object(downloader.subprocess, "run", return_value=result()), \
                    patch.object(downloader, "run_yt_dlp", side_effect=fake_run), \
                    patch.object(downloader, "ensure_h264", side_effect=fake_convert), \
                    patch.object(downloader, "stream_codecs", return_value=("h264", "aac")), \
                    patch.object(downloader, "get_proxy_settings", return_value=(None, None)), \
                    patch.dict(downloader.os.environ, {"VIDEO_RESULT_FILE": str(record)}), \
                    redirect_stdout(io.StringIO()):
                code = downloader.download_video("https://youtu.be/VIDEO_ID", output_dir=root, h264=True, **kwargs)
            recorded = [Path(line).name for line in record.read_text().splitlines()] if record.exists() else []
        return code, events, recorded

    def test_same_title_saved_with_id(self):
        clash = result(0, "[download] /x/Link in bio.mp4 has already been downloaded\n")
        code, calls, _, _ = self.invoke([clash, result()])
        self.assertEqual((code, len(calls)), (0, 2))
        self.assertTrue(calls[0][calls[0].index("-o") + 1].endswith("%(title)s.%(ext)s"))
        self.assertTrue(calls[1][calls[1].index("-o") + 1].endswith("%(title)s [%(id)s].%(ext)s"))

    def test_custom_template_never_renamed(self):
        clash = result(0, "[download] /x/a.mp4 has already been downloaded\n")
        code, calls, _, _ = self.invoke([clash], output_template="%(id)s.%(ext)s")
        self.assertEqual((code, len(calls)), (0, 1))

    def test_playlist_converts_every_video_after_the_whole_download(self):
        code, events, recorded = self.run_with_files(["a.webm", "b.webm"], allow_playlist=True)
        self.assertEqual(code, 0)
        self.assertEqual(events, ["download", ("convert", "a.webm"), ("convert", "b.webm")])
        self.assertEqual(recorded, ["a.webm", "b.webm"])

    def test_no_convert_only_records_the_file(self):
        code, events, recorded = self.run_with_files(["a.webm"], no_convert=True)
        self.assertEqual((code, events, recorded), (0, ["download"], ["a.webm"]))

    def test_auto_cookies_not_used_when_first_attempt_works(self):
        code, calls, _, _ = self.invoke(auto_cookies="chrome")
        self.assertEqual((code, len(calls)), (0, 1))
        self.assertNotIn("--cookies-from-browser", calls[0])

    def test_auto_cookies_retry_after_bot_check(self):
        code, calls, _, _ = self.invoke(
            [result(1, "ERROR: [youtube] VIDEO_ID: Sign in to confirm you're not a bot"), result()],
            auto_cookies="chrome")
        self.assertEqual((code, len(calls)), (0, 2))
        self.assertNotIn("--cookies-from-browser", calls[0])
        self.assertEqual(calls[1][1:3], ["--cookies-from-browser", "chrome"])

    def test_reddit_uses_sign_in_from_the_start(self):
        with tempfile.TemporaryDirectory() as root, \
                patch.object(downloader.subprocess, "run", return_value=result()), \
                patch.object(downloader, "run_yt_dlp", side_effect=[result()]) as run, \
                patch.object(downloader.reddit_photos, "download", return_value=None) as photos, \
                patch.object(downloader, "get_proxy_settings", return_value=(None, None)), \
                redirect_stdout(io.StringIO()):
            downloader.download_video("https://www.reddit.com/r/aww/comments/90bu6w/x/", output_dir=root, auto_cookies="chrome")
        self.assertEqual(photos.call_args.args[2], "chrome")
        self.assertEqual(run.call_args.args[0][1:3], ["--cookies-from-browser", "chrome"])

    def test_auto_cookies_skip_unrelated_failure(self):
        code, calls, _, _ = self.invoke(
            [result(1, "ERROR: [youtube] VIDEO_ID: Video unavailable")], auto_cookies="chrome")
        self.assertEqual((code, len(calls)), (1, 1))

    def test_default_folder_from_environment(self):
        with patch.dict(downloader.os.environ, {"VIDEO_DOWNLOAD_DIR": "/tmp/dave-dl"}), \
                patch.object(sys, "argv", ["x", "URL"]), \
                patch.object(downloader, "download_video", return_value=0) as dl, \
                self.assertRaises(SystemExit):
            downloader.main()
        self.assertEqual(dl.call_args.kwargs["output_dir"], "/tmp/dave-dl")

    def test_h264_prefers_youtube_h264_over_conversion(self):
        _, calls, _, _ = self.invoke(h264=True)
        spec = calls[0][calls[0].index("-f") + 1]
        self.assertTrue(spec.startswith("bestvideo[vcodec~='^(avc1|h264)']+bestaudio[acodec~='^(mp4a|aac)']/"))
        self.assertIn("[format_note!*=?watermark]", spec)
        self.assertTrue(spec.endswith("/best"))
        _, calls, _, _ = self.invoke(h264=True, quality="720p")
        self.assertIn("bestvideo[vcodec~='^(avc1|h264)'][height<=720]", calls[0][calls[0].index("-f") + 1])
        _, calls, _, _ = self.invoke(h264=True, format_spec="315+140")
        self.assertEqual(calls[0][calls[0].index("-f") + 1], "315+140")

    def test_h264_adds_sort_for_video_only(self):
        _, calls, _, _ = self.invoke(h264=True)
        self.assertIn(downloader.H264_SORT, calls[0])
        _, calls, _, _ = self.invoke(h264=True, audio_only=True)
        self.assertNotIn("-S", calls[0])

    def test_instagram_named_by_caption(self):
        with tempfile.TemporaryDirectory() as root, \
                patch.object(downloader.subprocess, "run", return_value=result()), \
                patch.object(downloader, "run_yt_dlp", side_effect=[result()]) as run, \
                patch.object(downloader, "get_proxy_settings", return_value=(None, None)), \
                redirect_stdout(io.StringIO()):
            downloader.download_video("https://www.instagram.com/reel/AbCdEfGh-I5/", output_dir=root)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--parse-metadata") + 1], downloader.CAPTION_AS_TITLE)
        self.assertLess(cmd.index("--parse-metadata"), cmd.index("--replace-in-metadata"))
        _, calls, _, _ = self.invoke()
        self.assertNotIn("--parse-metadata", calls[0])

    def test_reddit_photo_post_skips_yt_dlp(self):
        with tempfile.TemporaryDirectory() as root:
            shots = [Path(root) / "A (1 of 2).jpg", Path(root) / "A (2 of 2).jpg"]
            for shot in shots:
                shot.write_bytes(b"x")
            record = Path(root) / "record.txt"
            with patch.object(downloader.subprocess, "run", return_value=result()), \
                    patch.object(downloader, "run_yt_dlp") as run, \
                    patch.object(downloader.reddit_photos, "download", return_value=shots), \
                    patch.object(downloader, "get_proxy_settings", return_value=(None, None)), \
                    patch.dict(downloader.os.environ, {"VIDEO_RESULT_FILE": str(record)}), \
                    redirect_stdout(io.StringIO()):
                code = downloader.download_video("https://www.reddit.com/r/x/comments/1aaaaa4/a/", output_dir=root, h264=True)
            self.assertEqual(code, 0)
            run.assert_not_called()
            self.assertEqual(record.read_text().splitlines(), [str(shot) for shot in shots])

    def test_photos_never_converted(self):
        with patch.object(downloader, "stream_codecs", return_value=("mjpeg", None)):
            self.assertFalse(downloader.needs_h264(Path("/x/photo.jpg")))
            self.assertEqual(downloader.ensure_h264(Path("/x/photo.png")), Path("/x/photo.png"))

    def test_trailing_dots_removed_from_title(self):
        _, calls, _, _ = self.invoke()
        i = calls[0].index("--replace-in-metadata")
        self.assertEqual(calls[0][i + 1:i + 4], ["title", r"[\s.]+$", ""])

    def test_default_preserves_native_clients_without_provider(self):
        code, calls, providers, _ = self.invoke()
        self.assertEqual((code, len(calls), providers), (0, 1, 0))
        self.assertNotIn("--extractor-args", calls[0])
        self.assertNotIn("--cookies-from-browser", calls[0])
        self.assertIn("--no-playlist", calls[0])

    def test_opt_in_does_not_start_provider_for_success(self):
        code, calls, providers, _ = self.invoke(auto_po_token=True)
        self.assertEqual((code, len(calls), providers), (0, 1, 0))
        self.assertNotIn("--extractor-args", calls[0])

    def test_explicit_token_failure_uses_authorized_provider_after_first_attempt(self):
        code, calls, providers, _ = self.invoke([result(1, TOKEN), result()], auto_po_token=True)
        self.assertEqual((code, len(calls), providers), (0, 2, 1))
        self.assertNotIn("--extractor-args", calls[0])
        self.assertIn("youtube:player_client=mweb", calls[1])

    def test_token_requirement_without_setup_authorization_returns_failure(self):
        code, calls, providers, _ = self.invoke([result(1, TOKEN)])
        self.assertEqual((code, len(calls), providers), (1, 1, 0))

    def test_authorized_provider_failure_reaches_wpc_without_service_restart(self):
        with patch.object(downloader, "ensure_wpc_provider", return_value=True) as wpc, \
                patch.object(downloader, "restart_po_token_provider") as restart, \
                patch.object(downloader, "find_chrome_path", return_value="/synthetic/chrome"):
            code, calls, providers, _ = self.invoke(
                [result(1, TOKEN), result(1, "ERROR: [pot:bgutil:http] provider connection failed"), result()],
                auto_po_token=True)
        self.assertEqual((code, len(calls), providers, wpc.call_count), (0, 3, 1, 1))
        restart.assert_not_called()
        self.assertIn("youtubepot-wpc:browser_path=/synthetic/chrome", calls[2])

    def test_provider_setup_failure_preserves_original_exit(self):
        with tempfile.TemporaryDirectory() as root, \
                patch.object(downloader.subprocess, "run", return_value=result()), \
                patch.object(downloader, "run_yt_dlp", return_value=result(7, TOKEN)) as run, \
                patch.object(downloader, "ensure_po_token_provider", return_value=None), \
                redirect_stdout(io.StringIO()):
            code = downloader.download_video("URL", output_dir=root, auto_po_token=True)
        self.assertEqual((code, run.call_count), (7, 1))

    def test_non_token_failures_do_not_install_or_retry_formats(self):
        for diagnostic in (
            "ERROR: The read operation timed out",
            TOKEN + "\nERROR: Connection timed out",
            "ERROR: Requested format is not available",
            "WARNING: Only images are available\nERROR: Requested format is not available",
            "ERROR: nsig extraction failed",
            "ERROR: Sign in to confirm you're not a bot",
            "WARNING: PO Token missing\nERROR: ffmpeg failed",
            SKIPPED_TOKEN_WARNING + "\nERROR: Postprocessing: ffmpeg not found. Please install or provide the path using --ffmpeg-location",
            SKIPPED_TOKEN_WARNING + "\nERROR: unable to open for writing: Permission denied",
            SKIPPED_TOKEN_WARNING + "\nERROR: HTTP Error 403\nERROR: Postprocessing: ffmpeg failed",
            "ERROR: transport failed",
        ):
            with self.subTest(diagnostic=diagnostic):
                code, calls, providers, _ = self.invoke([result(1, diagnostic)], auto_po_token=True)
                self.assertEqual((code, len(calls), providers), (1, 1, 0))

    def test_real_warning_shape_plus_real_format_failure_can_recover(self):
        code, calls, providers, _ = self.invoke(
            [result(1, SKIPPED_TOKEN_WARNING + "\nERROR: Requested format is not available"), result()],
            auto_po_token=True)
        self.assertEqual((code, len(calls), providers), (0, 2, 1))

    def test_403_only_uses_bounded_progressive_retry(self):
        code, calls, providers, _ = self.invoke([result(1, "HTTP Error 403"), result()], auto_po_token=True)
        self.assertEqual((code, len(calls), providers), (0, 2, 0))
        self.assertIn("protocol!*=m3u8", calls[1][calls[1].index("-f") + 1])

    def test_metadata_and_format_listing_do_not_start_provider_or_force_android(self):
        code, calls, providers, info = self.invoke(info_only=True, auto_po_token=True)
        self.assertEqual((code, len(calls), providers), (0, 0, 0))
        self.assertNotIn("--extractor-args", info.args[0])
        code, calls, providers, _ = self.invoke(list_formats=True, auto_po_token=True)
        self.assertEqual((code, len(calls), providers), (0, 1, 0))
        self.assertNotIn("--extractor-args", calls[0])

    def test_browser_and_file_cookies_survive_token_retry(self):
        for option, flag in (("cookies_from_browser", "--cookies-from-browser"), ("cookies_file", "--cookies")):
            with self.subTest(option=option):
                code, calls, providers, _ = self.invoke(
                    [result(1, TOKEN), result()], auto_po_token=True, **{option: "synthetic"})
                self.assertEqual((code, providers), (0, 1))
                self.assertIn(flag, calls[1])
                self.assertIn("youtube:player_client=web_safari", calls[1])

    def test_incompatible_cookie_client_fails_before_download(self):
        for client in ("android", "android_vr", "ios", "tv_simply"):
            code, calls, providers, _ = self.invoke(cookies_file="synthetic.txt", player_client=client)
            self.assertEqual((code, len(calls), providers), (2, 0, 0))

    def test_explicit_non_web_client_does_not_install_web_token_provider(self):
        code, calls, providers, _ = self.invoke([result(1, TOKEN)], auto_po_token=True, player_client="android")
        self.assertEqual((code, len(calls), providers), (2, 1, 0))

    def test_custom_formats_audio_playlist_subtitles_and_runtime_preserved(self):
        code, calls, providers, _ = self.invoke(
            format_spec="bestaudio", audio_only=True, subtitles=True,
            subtitle_lang="fr", allow_playlist=True, js_runtimes="node")
        self.assertEqual(code, 0)
        for expected in ("-x", "mp3", "-f", "bestaudio", "--write-subs", "--write-auto-subs", "fr", "node"):
            self.assertIn(expected, calls[0])
        self.assertNotIn("--no-playlist", calls[0])

    def test_legacy_android_is_explicit_and_cookies_take_precedence(self):
        _, calls, _, _ = self.invoke(use_android_client=True)
        self.assertIn("youtube:player_client=android", calls[0])
        _, calls, _, _ = self.invoke(use_android_client=True, cookies_file="synthetic.txt")
        self.assertNotIn("youtube:player_client=android", calls[0])

    def test_client_change_retains_token_and_provider_configuration(self):
        cmd = ["yt-dlp", "--extractor-args", "youtube:player_client=mweb;po_token=mweb.gvs+FAKE",
               "--extractor-args", "youtubepot-wpc:browser_path=/synthetic/chrome", "URL"]
        actual = downloader.with_player_client(cmd, "web_safari")
        self.assertIn("youtube:po_token=mweb.gvs+FAKE;player_client=web_safari", actual)
        self.assertIn("youtubepot-wpc:browser_path=/synthetic/chrome", actual)
        self.assertEqual(sum(value.startswith("youtube:") for value in actual), 1)

    def test_capture_diagnostics_without_cookies(self):
        with redirect_stdout(io.StringIO()):
            actual = downloader.run_yt_dlp([sys.executable, "-c", "import sys; print('ERROR: missing PO Token', file=sys.stderr); sys.exit(1)"])
        self.assertEqual(actual.returncode, 1)
        self.assertTrue(downloader.has_pot_error(actual))

    def test_success_warning_and_empty_diagnostics_are_not_failures(self):
        self.assertFalse(downloader.has_pot_error(result(0, TOKEN)))
        self.assertFalse(downloader.has_pot_error(subprocess.CompletedProcess([], 1)))

    def test_cli_default_and_explicit_authorization(self):
        for flags, expected in (([], False), (["--auto-po-token"], True), (["--no-auto-po-token"], False)):
            with patch.object(sys, "argv", ["download_video.py", "URL", *flags]), \
                    patch.object(downloader, "download_video", return_value=0) as download:
                with self.assertRaises(SystemExit) as exited:
                    downloader.main()
                self.assertEqual(exited.exception.code, 0)
                self.assertEqual(download.call_args.kwargs["auto_po_token"], expected)
                self.assertFalse(download.call_args.kwargs["use_android_client"])


if __name__ == "__main__":
    unittest.main()
