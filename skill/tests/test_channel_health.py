#!/usr/bin/env python3
"""Read-only graphical health reports with synthetic subscription snapshots."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import channels
import channel_health as health


def fixture(now):
    channel = {"name": "PRIVATE_NAME", "last_check": now-60, "failed": {"abc": 3},
               "retry_after": {"abc": now-1}, "failure_details": {},
               "downloaded": [{"id": "ok", "file": "/PRIVATE/PATH.mp4", "at": now-100,
                               "title": "PRIVATE_TITLE"},
                              {"id": "older", "file": "/old.mp4", "at": now-90000},
                              {"id": "not_saved", "file": None, "at": now-10}]}
    data = {"channels": {"private": channel,
                         "paused": {"name": "PAUSED", "paused": True, "failed": {}, "downloaded": []}},
            "hourly_stagger": {"groups": {"private": 0, "paused": 1},
                               "last_group_at": now-600, "next_group": 1}}
    return data


class HealthReport(unittest.TestCase):
    def test_summary_uses_observed_counts_and_omits_private_data(self):
        now = int(time.time())
        original = fixture(now)
        copy = json.dumps(original)
        result = health.summarize(channels, original,
                                  {"channels": dict(channels.DEFAULTS, every="1d", after_download=["private"])},
                                  {"state": "on", "staggered": True, "exit": 0}, False,
                                  {"refresh": 5, "refresh_errors": 0, "notifications": 2, "notification_errors": 0},
                                  now)
        self.assertEqual(1, result["active"])
        self.assertEqual(1, result["paused"])
        self.assertEqual(1, result["daily_checked_24h"])
        self.assertEqual(1, result["group_count"])
        self.assertEqual(1, result["saved_24h"])
        self.assertEqual(1, result["pending_retries"])
        self.assertEqual(1, result["escalated_retries"])
        self.assertEqual("Attention", result["status"])
        self.assertEqual(copy, json.dumps(original))
        self.assertNotIn("PRIVATE", json.dumps(result) + health.render_svg(result))
        self.assertIn("1 / 1", health.render_svg(result))

    def test_lock_inspection_does_not_create_or_truncate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "channels-run.lock"
            self.assertFalse(health.run_active(root))
            self.assertFalse(path.exists())
            path.write_text("unchanged")
            with path.open("rb") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertTrue(health.run_active(root))
                self.assertEqual("unchanged", path.read_text())
            self.assertFalse(health.run_active(root))

    def test_receipts_window_and_unavailable(self):
        now = int(time.time())
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "channels.log"
            self.assertIsNone(health.receipt_counts(p, now)["refresh"])
            recent = datetime.fromtimestamp(now-3600).strftime("%Y-%m-%d %H:%M")
            old = datetime.fromtimestamp(now-90000).strftime("%Y-%m-%d %H:%M")
            p.write_text(f"{recent}  Post-download catalog refresh completed for x.\n"
                         f"{recent}  Post-download catalog refresh failed (1); videos retained.\n"
                         f"{old}  Post-batch notification completed.\n")
            result = health.receipt_counts(p, now)
            self.assertEqual(1, result["refresh"])
            self.assertEqual(1, result["refresh_errors"])
            self.assertEqual(0, result["notifications"])

    def test_cli_is_read_only_with_own_state_and_renders_png(self):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg or "librsvg" not in subprocess.run([ffmpeg, "-decoders"], capture_output=True,
                                                          text=True).stdout:
            self.skipTest("FFmpeg with SVG decoder unavailable")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state.json"
            state.write_text(json.dumps(fixture(int(time.time()))))
            before = state.read_bytes()
            output = root / "card.png"
            runtime = root / "runtime"
            runtime.mkdir()
            env = dict(os.environ, VIDEO_CHANNELS_FILE=str(state), VIDEO_CHANNELS_RUNTIME=str(runtime),
                       VIDEO_SETTINGS_LOCAL=str(root / "local.json"))
            result = subprocess.run([sys.executable, "-B", str(Path(channels.__file__)),
                                     "health-card", "--output", str(output)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(0, result.returncode, result.stdout)
            self.assertEqual(before, state.read_bytes())
            self.assertFalse((runtime / "channels-state.lock").exists())
            self.assertFalse((runtime / "channels-run.lock").exists())
            self.assertEqual(b"\x89PNG\r\n\x1a\n", output.read_bytes()[:8])
            summary = json.loads(result.stdout)["report"]
            self.assertEqual("off (test list)", summary["schedule"])
            self.assertEqual(1, summary["saved_24h"])


if __name__ == "__main__":
    unittest.main()
