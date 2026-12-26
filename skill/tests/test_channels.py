#!/usr/bin/env python3
"""Channel subscriptions (no network: YouTube's listing and the downloads are stand-ins)."""

import argparse
import importlib.util
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("channels", Path(__file__).parents[1] / "scripts/channels.py")
channels = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(channels)

CHANNEL = "UC" + "a" * 22


def video(number: int, title: str = None, **more) -> dict:
    return {"id": f"video{number:06d}", "title": title or f"Video {number}", "duration": 60 + number,
            "timestamp": 1_700_000_000 + number * 86400, "live_status": None, "availability": None, "tab": "videos", **more}


class Words(unittest.TestCase):
    def test_intervals(self):
        self.assertEqual(channels.parse_interval("30m"), 1800)
        self.assertEqual(channels.parse_interval("2 hours"), 7200)
        self.assertEqual(channels.parse_interval("1d"), 86400)
        self.assertEqual(channels.parse_interval("1w"), 604800)
        self.assertEqual(channels.interval_words("1h"), "every hour")
        self.assertEqual(channels.interval_words("90m"), "every 90 minutes")
        for bad in ("5m", "soon", "2"):
            with self.assertRaises(channels.Problem):
                channels.parse_interval(bad)

    def test_file_names(self):
        self.assertIsNone(channels.name_template("{title}", "Some Channel"))
        self.assertIsNone(channels.name_template("{title}.mp4", "Some Channel"))
        self.assertEqual(channels.name_template("{date} {title} [{id}]", "x"),
                         "%(upload_date>%Y-%m-%d)s %(title)s [%(id)s].%(ext)s")
        self.assertEqual(channels.name_template("{channel} - {title}", "A/B: 100%"), "A B 100%% - %(title)s.%(ext)s")
        self.assertEqual(channels.name_template("%(uploader)s %(title)s", "x"), "%(uploader)s %(title)s.%(ext)s")
        for bad in ("{season} {title}", "{channel}/{title}"):
            with self.assertRaises(channels.Problem):
                channels.name_template(bad, "x")

    def test_channel_addresses(self):
        for text, address in (
            ("@some.name", "https://www.youtube.com/@some.name"),
            ("https://www.youtube.com/@some.name/videos", "https://www.youtube.com/@some.name"),
            ("youtube.com/@some.name/shorts?x=1", "https://www.youtube.com/@some.name"),
            (CHANNEL, f"https://www.youtube.com/channel/{CHANNEL}"),
            (f"https://m.youtube.com/channel/{CHANNEL}/featured", f"https://www.youtube.com/channel/{CHANNEL}"),
            ("https://www.youtube.com/c/OldName", "https://www.youtube.com/c/OldName"),
        ):
            self.assertEqual(channels.channel_address(text), address, text)
        for bad in ("https://vimeo.com/@x", "https://www.youtube.com/", "https://www.youtube.com/playlist?list=PL1",
                    "https://www.youtube.com.evil.example/@x"):
            with self.assertRaises(channels.Problem):
                channels.channel_address(bad)


class Subscriptions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"VIDEO_CHANNELS_FILE": str(root / "channels.json"),
                                           "VIDEO_CHANNELS_RUNTIME": str(root / "runtime"),
                                           "VIDEO_SETTINGS_LOCAL": str(root / "settings.local.json")})
        self.env.start()
        self.settings = {"download_folder": str(root / "Downloads"), "channels": dict(channels.DEFAULTS, chosen=True)}
        self.online = [video(n) for n in (3, 2, 1)]  # newest first, as YouTube lists them
        self.fetched = []
        self.failing = set()
        patches = [
            patch.object(channels, "listing", self.listing),
            patch.object(channels, "fetch", self.fetch),
            patch.object(channels, "load_settings", lambda: self.settings),
            patch.object(channels, "use_runtime", lambda: None),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.addCleanup(self.env.stop)
        self.addCleanup(self.temp.cleanup)

    def listing(self, address, tab, limit):
        entries = [dict(e, tab=tab) for e in self.online] if tab == "videos" else []
        return {"channel_id": CHANNEL, "channel": "Some Channel", "uploader_id": "@some"}, entries[:limit]

    def fetch(self, entries, chan, settings):
        self.fetched.append([e["id"] for e in entries])
        return [(e, e["id"] not in self.failing, [Path(f"/x/{e['title']}.mp4")] if e["id"] not in self.failing else []) for e in entries]

    def run_cmd(self, *argv) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            self.code = channels.main(list(argv))
        return out.getvalue()

    def chan(self) -> dict:
        return json.loads(Path(os.environ["VIDEO_CHANNELS_FILE"]).read_text())["channels"]["some-channel"]

    def test_add_downloads_nothing_old(self):
        text = self.run_cmd("add", "@some", "--every", "2h")
        self.assertIn("Following Some Channel", text)
        self.assertIn("every 2 hours", text)
        self.assertEqual(self.fetched, [])
        self.assertEqual(len(self.chan()["seen"]), 3)
        self.assertEqual(self.run_cmd("check"), "Some Channel: nothing new\n")
        self.assertIn("already set up", self.run_cmd("add", "@some"))

    def test_add_with_latest(self):
        self.run_cmd("add", "@some", "--latest", "2")
        self.assertEqual(self.fetched, [["video000002", "video000003"]])  # oldest first
        self.assertEqual(len(self.chan()["downloaded"]), 2)

    def test_new_videos_oldest_first_once(self):
        self.run_cmd("add", "@some")
        self.online = [video(5), video(4)] + self.online
        self.assertIn("2 new video(s) downloaded", self.run_cmd("check"))
        self.assertEqual(self.fetched, [["video000004", "video000005"]])
        self.assertIn("nothing new", self.run_cmd("check"))
        self.assertEqual(len(self.fetched), 1)

    def test_premieres_wait_and_filters_apply(self):
        self.run_cmd("add", "@some", "--skip", "trailer", "--match", "video|premiere")
        self.online = [video(7, "Premiere", live_status="is_upcoming"), video(6, "Video trailer"),
                       video(5, "Podcast"), video(4, "Members", availability="subscriber_only")] + self.online
        self.assertIn("nothing new", self.run_cmd("check"))
        self.online[0]["live_status"] = None
        self.assertIn("1 new video(s) downloaded", self.run_cmd("check"))
        self.assertEqual(self.fetched, [["video000007"]])

    def test_failures_stay_pending_with_daily_backoff(self):
        self.run_cmd("add", "@some")
        self.online = [video(4)] + self.online
        self.failing = {"video000004"}
        for _ in range(channels.RETRY_FAST_TRIES):
            self.assertIn("1 failed", self.run_cmd("check"))
            self.assertEqual(self.code, 1)
        self.assertEqual(self.chan()["failed"]["video000004"],channels.RETRY_FAST_TRIES)
        self.assertGreaterEqual(self.chan()["retry_after"]["video000004"],int(channels.time.time())+86398)
        self.assertEqual("",self.run_cmd("check","--due"))
        self.assertEqual(len(self.fetched),channels.RETRY_FAST_TRIES)
        self.failing.clear()
        self.assertIn("1 new video(s) downloaded",self.run_cmd("check"))
        self.assertFalse(self.chan()["failed"])
        self.assertFalse(self.chan()["retry_after"])

    def test_staggered_retry_due_without_full_channel_check(self):
        self.run_cmd("add","@some")
        self.failing={"video000002"}
        self.run_cmd("get","some","video000002")
        with channels.saved() as data:
            key=next(iter(data["channels"]))
            data["channels"][key]["retry_after"]["video000002"]=1
            data["hourly_stagger"]={"groups":{key:0},"last_group_at":int(channels.time.time()),"next_group":1}
        self.settings["channels"]["every"]="1d"
        self.failing.clear()
        self.online=[video(10)]+self.online
        out=self.run_cmd("check","--due","--staggered")
        self.assertIn("retry 1 succeeded",out)
        self.assertEqual(self.fetched[-1],["video000002"])
        self.assertFalse(self.chan()["failed"])

    def test_failure_report_and_confirmed_exact_skip(self):
        self.run_cmd("add","@some")
        key=next(iter(json.loads(channels.state_file().read_text())["channels"]))
        entry=video(4,"Example episode",_failure_reason="Network connection or timeout")
        for _ in range(3):
            channels.record(key,[(entry,False,[])],True)
        rows=json.loads(self.run_cmd("failures","--json"))
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["video_id"],rows[0]["attempts"],rows[0]["reason"]),("video000004",3,"Network connection or timeout"))
        self.run_cmd("skip-failed","some","video000004")
        self.assertIn("video000004",self.chan()["failed"])
        self.run_cmd("skip-failed","some","video000004","--confirm")
        self.assertNotIn("video000004",self.chan()["failed"])
        self.assertIn("video000004",self.chan()["seen"])
        self.assertEqual(json.loads(self.run_cmd("failures","--json")),[])
        self.online=[video(4)]+self.online
        self.assertIn("nothing new",self.run_cmd("check"))
        self.assertEqual(self.chan()["skipped_failed"]["video000004"]["reason"],"Network connection or timeout")

    def test_failed_manual_baseline_and_older_ids_are_retried(self):
        self.run_cmd("add", "@some")
        self.failing = {"video000002", "oldvideo001"}
        self.run_cmd("get", "some", "video000002", "oldvideo001")
        self.assertEqual(set(self.chan()["failed"]), self.failing)
        self.online = [video(n) for n in range(25, 10, -1)]  # both failed IDs outside recent look
        self.failing.clear()
        self.run_cmd("check")
        # Exact prior failed IDs are retried as well as new uploads.
        self.assertTrue({"video000002", "oldvideo001"} <= set(self.fetched[-1]))
        self.assertFalse(self.chan()["failed"])
        self.assertTrue({"video000002", "oldvideo001"} <= {item["id"] for item in self.chan()["downloaded"]})

    def test_exact_id_get_fills_titles_from_other_tabs(self):
        self.run_cmd("add", "@some")
        normal_listing = self.listing
        def with_shorts(address, tab, limit):
            if tab == "shorts":
                return {}, [dict(video(4, "Short Title"), tab="shorts")]
            return normal_listing(address, tab, limit)
        with patch.object(channels, "listing", with_shorts):
            self.run_cmd("get", "some", "video000002", "video000004")
        self.assertEqual({item["id"]: item["title"] for item in self.chan()["downloaded"]},
                         {"video000002": "Video 2", "video000004": "Short Title"})

    def test_group_prefetches_two_independent_channels_while_writer_stays_ordered(self):
        self.run_cmd("add", "@some")
        with channels.saved() as data:
            base = data["channels"]["some-channel"]
            data["channels"].clear()
            for index in range(4):
                data["channels"][str(index)] = dict(base, name=str(index), address=f"test/{index}",
                                                      channel_id="UC" + str(index)*22)
        first_two = threading.Barrier(2, timeout=4)
        third_started = threading.Event()
        lock = threading.Lock()
        active = peak = 0
        fetch_order = []
        def probe(address, tab, limit):
            nonlocal active, peak
            index = int(address.rsplit("/", 1)[1])
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                if index < 2:
                    first_two.wait()
                if index == 2:
                    third_started.set()
                return {}, [video(4+index)]
            finally:
                with lock:
                    active -= 1
        def writer(entries, chan, settings):
            if not fetch_order:
                self.assertTrue(third_started.wait(4), "next discovery must overlap the first writer")
            fetch_order.append(chan["name"])
            return self.fetch(entries, chan, settings)
        with patch.object(channels, "listing", probe), patch.object(channels, "fetch", writer):
            self.run_cmd("check")
        self.assertEqual(self.code, 0)
        self.assertEqual(peak, 2)
        self.assertEqual(fetch_order, ["0", "1", "2", "3"])
        with channels.saved(write=False) as data:
            self.assertTrue(all(len(chan["downloaded"]) == 1 for chan in data["channels"].values()))

    def test_failed_probe_does_not_block_another_channel_or_record_check(self):
        self.run_cmd("add", "@some")
        with channels.saved() as data:
            base = data["channels"]["some-channel"]
            base["last_check"] = 123
            data["channels"]["other"] = dict(base, name="Other", address="test/other")
        def probe(address, tab, limit):
            if address == "test/other":
                return {}, [video(4)]
            raise channels.Problem("listing unavailable")
        with patch.object(channels, "listing", probe):
            report = self.run_cmd("check")
        self.assertEqual(self.code, 1)
        self.assertIn("listing unavailable", report)
        with channels.saved(write=False) as data:
            self.assertEqual(data["channels"]["some-channel"]["last_check"], 123)
            self.assertFalse(data["channels"]["some-channel"]["downloaded"])
            self.assertEqual(len(data["channels"]["other"]["downloaded"]), 1)

    def test_prefetched_state_is_revalidated_before_writing(self):
        self.run_cmd("add", "@some")
        signature = channels.discovery_signature(self.chan(), self.settings)
        prefetch = (signature, [video(4)], None)
        with channels.saved() as data:
            data["channels"]["some-channel"]["paused"] = True
        self.assertEqual(channels.check_channel("some-channel", self.settings,
                                                prefetched=prefetch, allow_paused=False), (0,0,False))
        self.assertFalse(self.fetched)
        with channels.saved() as data:
            data["channels"]["some-channel"]["paused"] = False
            data["channels"]["some-channel"]["shorts"] = True
        self.online = [video(5)]
        channels.check_channel("some-channel", self.settings, prefetched=prefetch)
        self.assertEqual(self.fetched, [["video000005"]])
        with channels.saved() as data:
            data["channels"].clear()
        self.assertEqual(channels.check_channel("some-channel", self.settings,
                                                prefetched=prefetch), (0,0,False))

    def test_due_follows_each_channels_interval(self):
        self.run_cmd("add", "@some", "--every", "1h")
        self.online = [video(4)] + self.online
        self.assertEqual(self.run_cmd("check", "--due"), "")  # checked a moment ago; quiet
        data = json.loads(Path(os.environ["VIDEO_CHANNELS_FILE"]).read_text())
        data["channels"]["some-channel"]["last_check"] -= 3600
        Path(os.environ["VIDEO_CHANNELS_FILE"]).write_text(json.dumps(data))
        self.assertIn("1 new video(s) downloaded", self.run_cmd("check", "--due"))
        self.run_cmd("set", "some", "--pause")
        self.online = [video(5)] + self.online
        self.assertEqual(self.run_cmd("check"), "No channels to check.\n")

    def fetch_files(self, entries, chan, settings):
        folder = channels.folder_of(chan, settings)
        folder.mkdir(parents=True, exist_ok=True)
        results = []
        for entry in entries:
            path = folder / (entry["id"] + ".mp4")
            if entry["id"] in self.failing:
                results.append((entry, False, []))
                continue
            path.write_bytes(b"new video")
            results.append((entry, True, [path]))
        channels.after_download(chan, settings, results)
        return results

    def test_one_notification_for_hourly_group_despite_multiple_channel_refreshes(self):
        self.settings["channels"]["every"] = "1d"
        self.run_cmd("add", "@some")
        with channels.saved() as data:
            second = dict(data["channels"]["some-channel"], name="Second Channel")
            data["channels"]["second-channel"] = second
            data["hourly_stagger"] = {"groups": {"some-channel": 0, "second-channel": 0}}
        self.settings["channels"].update(after_download=["refresh"], after_batch=["announce"])
        self.online = [video(5), video(4)] + self.online
        self.failing = {"video000005"}  # even partial success triggers one generic notice
        commands = []
        def command(argv, **kwargs):
            commands.append(argv)
            if argv == ["announce"]:
                self.assertNotIn("VIDEO_CHANNEL_FOLDER", kwargs["env"])
            else:
                self.assertTrue(kwargs["env"]["VIDEO_CHANNEL_FOLDER"].endswith("Channel"))
            return argparse.Namespace(returncode=0)
        with patch.object(channels, "fetch", self.fetch_files), \
                patch.object(channels.subprocess, "run", command), \
                patch.object(channels.time, "time", return_value=1_800_000_000):
            self.run_cmd("check", "--due", "--staggered")
            self.assertEqual(self.code, 1)
        self.assertEqual(commands, [["refresh"], ["refresh"], ["announce"]])

    def test_manual_get_notification_and_noop_failure_audio(self):
        self.run_cmd("add", "@some")
        self.settings["channels"].update(after_download=["refresh"], after_batch=["announce"])
        commands = []
        def command(argv, **kwargs):
            commands.append(argv)
            return argparse.Namespace(returncode=0)
        with patch.object(channels, "fetch", self.fetch_files), patch.object(channels.subprocess, "run", command):
            self.run_cmd("get", "some", "1-2")
            self.assertEqual(commands, [["refresh"], ["announce"]])
            self.run_cmd("get", "some", "1-2")  # already downloaded
            self.assertEqual(commands, [["refresh"], ["announce"]])
            self.failing = {"video000001"}
            self.run_cmd("get", "some", "3")
            self.assertEqual(commands, [["refresh"], ["announce"]])
            self.failing.clear()
            self.run_cmd("set", "some", "--audio")
            self.run_cmd("get", "some", "3")  # audio-only setting is authoritative
            self.assertEqual(commands, [["refresh"], ["announce"]])

    def test_add_latest_notifies_once(self):
        self.settings["channels"].update(after_download=["refresh"], after_batch=["announce"])
        with patch.object(channels, "fetch", self.fetch_files), \
                patch.object(channels.subprocess, "run", return_value=argparse.Namespace(returncode=0)) as command:
            self.run_cmd("add", "@some", "--latest", "2")
            self.assertEqual([c.args[0] for c in command.call_args_list], [["refresh"], ["announce"]])

    def test_staggered_entry_point_reserves_one_group_per_hour(self):
        self.run_cmd("add", "@some")
        self.online = [video(4)] + self.online
        now = 1_800_000_000
        with patch.object(channels.time, "time", return_value=now):
            self.assertIn("1 new video(s) downloaded", self.run_cmd("check", "--due", "--staggered"))
        self.online.insert(0, video(5))
        with patch.object(channels.time, "time", return_value=now + 15 * 60):
            self.assertEqual(self.run_cmd("check", "--due", "--staggered"), "")
            # A manual check is independent of the scheduled group.
            self.assertIn("1 new video(s) downloaded", self.run_cmd("check", "some"))
        schedule = json.loads(Path(os.environ["VIDEO_CHANNELS_FILE"]).read_text())["hourly_stagger"]
        self.assertEqual(schedule["next_group"], 1)
        self.assertEqual(len(self.chan()["downloaded"]), 2)

    def test_skipped_wake_does_not_reserve_group(self):
        self.run_cmd("add", "@some")
        with channels.one_run_at_a_time(quiet=False):
            # A quiet launchd check exits without touching subscription scheduling.
            with self.assertRaises(SystemExit) as caught:
                self.run_cmd("check", "--due", "--staggered")
            self.assertEqual(caught.exception.code, 0)
        state = json.loads(Path(os.environ["VIDEO_CHANNELS_FILE"]).read_text())
        self.assertNotIn("hourly_stagger", state)

    def test_set_and_folder(self):
        self.run_cmd("add", "@some")
        chan = self.chan()
        self.assertEqual(channels.folder_of(chan, self.settings), Path(self.settings["download_folder"]) / "Some Channel")
        text = self.run_cmd("set", "Some Channel", "--name", "Mine", "--folder", "~/Movies/{channel}", "--filename", "{date} {title}")
        self.assertIn("name “Mine”", text)
        self.assertEqual(channels.folder_of(self.chan(), self.settings), Path.home() / "Movies/Mine")
        self.assertIn("Nothing to change", self.run_cmd("set", "mine"))
        self.assertIn("{season}", self.run_cmd("set", "mine", "--filename", "{season}"))
        self.assertIn("Stopped following Mine", self.run_cmd("remove", "@some"))

    def test_older_videos_by_number_search_and_date(self):
        self.run_cmd("add", "@some")
        text = self.run_cmd("videos", "some")
        self.assertIn("    1. 2023-11-17", text)
        self.assertIn("Video 1  [video000001]", text)
        self.run_cmd("get", "some", "2-3", "video000003")
        self.assertEqual(self.fetched[-1], ["video000001", "video000002", "video000003"])
        self.assertIn("2 already downloaded", self.run_cmd("get", "some", "2-3"))
        self.assertEqual(len(self.fetched), 1)
        self.run_cmd("get", "some", "--search", "video 3", "--list")
        self.assertEqual(len(self.fetched), 1)  # --list downloads nothing
        self.run_cmd("get", "some", "--since", "2023-11-17", "--until", "2023-11-17", "--again")
        self.assertEqual(self.fetched[-1], ["video000003"])
        self.assertIn("✓ downloaded", self.run_cmd("videos", "some", "--latest", "1"))
        self.assertIn("Say which videos", self.run_cmd("get", "some"))
        self.assertIn("no video number 9", self.run_cmd("get", "some", "9"))

    def test_defaults_are_asked_once_then_followed(self):
        self.settings["channels"].pop("chosen")
        text = self.run_cmd("add", "@some")
        self.assertEqual(self.code, 4)
        self.assertIn("Ask the person", text)
        self.assertFalse(Path(os.environ["VIDEO_CHANNELS_FILE"]).exists())
        Path(os.environ["VIDEO_SETTINGS_LOCAL"]).write_text('{"download_folder": "~/Elsewhere"}')
        with patch.object(channels, "load_settings", lambda: self.settings):
            text = self.run_cmd("defaults", "--parent", "~/Movies/YouTube/", "--filename", "{date} {title}", "--every", "6h", "--shorts")
        saved = json.loads(Path(os.environ["VIDEO_SETTINGS_LOCAL"]).read_text())
        self.assertEqual(saved, {"download_folder": "~/Elsewhere", "channels": {
            "folder": "~/Movies/YouTube/{channel}", "filename": "{date} {title}", "every": "6h", "shorts": True, "chosen": True}})
        self.settings["channels"].update(saved["channels"])
        self.assertIn("every 6 hours", self.run_cmd("add", "@some", "--quality", "720p"))
        chan = self.chan()
        self.assertEqual(channels.folder_of(chan, self.settings), Path.home() / "Movies/YouTube/Some Channel")
        self.assertEqual(channels.tabs_of(chan, self.settings), ["videos", "shorts"])
        self.assertEqual(channels.opt(chan, self.settings, "quality"), "720p")
        self.assertIn("Its own choices: quality", self.run_cmd("list"))
        self.run_cmd("set", "some", "--no-shorts", "--default", "quality")
        self.assertEqual(channels.tabs_of(self.chan(), self.settings), ["videos"])
        self.assertIsNone(channels.opt(self.chan(), self.settings, "quality"))

    def test_picks(self):
        args = argparse.Namespace(picks=["https://youtu.be/video000002?t=3", "1"], search=None, since=None, until=None,
                                  latest=None, all=False)
        self.assertEqual([e["id"] for e in channels.choose(self.online, args)], ["video000003", "video000002"])



class StaggeredSchedule(unittest.TestCase):
    def setUp(self):
        self.settings = {"channels": dict(channels.DEFAULTS, every="1d")}
        self.data = {"channels": {f"channel-{i:03}": {"name": str(i), "last_check": 1} for i in range(153)}}
        self.now = 1_800_000_000

    def test_first_group_waits_until_top_of_hour(self):
        self.assertEqual(channels.stagger_due(self.data, self.settings, self.now - 900), [])
        self.assertNotIn("last_group_at", self.data["hourly_stagger"])
        self.assertEqual(len(channels.stagger_due(self.data, self.settings, self.now)), 7)

    def test_balanced_daily_groups_and_stability(self):
        schedule = channels.stagger_groups(self.data, self.settings)
        groups = dict(schedule["groups"])
        sizes = [list(groups.values()).count(i) for i in range(24)]
        self.assertEqual(sorted(sizes), [6] * 15 + [7] * 9)
        self.data["channels"].pop("channel-000")
        self.data["channels"]["new-channel"] = {"name": "New"}
        updated = channels.stagger_groups(self.data, self.settings)["groups"]
        self.assertEqual(updated["new-channel"], 0)
        self.assertEqual({k: v for k, v in groups.items() if k != "channel-000"},
                         {k: v for k, v in updated.items() if k != "new-channel"})

    def test_all_channels_once_no_catchup_storm(self):
        seen = []
        for i in range(24):
            now = self.now + 3600 * i + (10 * 3600 if i > 10 else 0)
            keys = channels.stagger_due(self.data, self.settings, now)
            self.assertIn(len(keys), (6, 7))
            seen += keys
            self.assertEqual(channels.stagger_due(self.data, self.settings, now + 900), [])
        self.assertEqual(len(seen), 153)
        self.assertEqual(set(seen), set(self.data["channels"]))
        self.assertEqual(self.data["hourly_stagger"]["next_group"], 0)

    def test_faster_override_and_paused_channel(self):
        self.data["channels"]["channel-000"]["paused"] = True
        self.data["channels"]["fast"] = {"every": "15m", "last_check": self.now - 900}
        self.data["channels"]["slow"] = {"every": "2d", "last_check": self.now}
        keys = channels.stagger_due(self.data, self.settings, self.now)
        self.assertNotIn("channel-000", keys)
        self.assertIn("fast", keys)
        self.assertNotIn("slow", keys)
        self.data["channels"]["fast"]["last_check"] = self.now
        self.assertEqual(channels.stagger_due(self.data, self.settings, self.now + 900), ["fast"])

    def test_launchd_stagger_preference_and_no_immediate_download(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            agent = folder / "agent.plist"
            local = folder / "settings.json"
            with patch.object(channels, "agent_file", return_value=agent), \
                    patch.object(channels, "local_settings_file", return_value=local), \
                    patch.object(channels, "runtime_dir", return_value=folder), \
                    patch.object(channels.subprocess, "run", return_value=argparse.Namespace(returncode=0)):
                with redirect_stdout(io.StringIO()):
                    channels.cmd_schedule(argparse.Namespace(action="on", staggered=True), self.settings)
                config = channels.plistlib.loads(agent.read_bytes())
                self.assertIn("--staggered", config["ProgramArguments"])
                self.assertIn("--due", config["ProgramArguments"])
                self.assertFalse(config["RunAtLoad"])
                self.assertEqual(config["StartCalendarInterval"], [{"Minute": i} for i in range(0, 60, 15)])
                self.assertTrue(json.loads(local.read_text())["channels"]["hourly_stagger"])
                with redirect_stdout(io.StringIO()):
                    channels.cmd_schedule(argparse.Namespace(action="on", staggered=None), self.settings)
                self.assertIn("--staggered", channels.plistlib.loads(agent.read_bytes())["ProgramArguments"])
                with redirect_stdout(io.StringIO()):
                    channels.cmd_schedule(argparse.Namespace(action="on", staggered=False), self.settings)
                config = channels.plistlib.loads(agent.read_bytes())
                self.assertNotIn("--staggered", config["ProgramArguments"])
                self.assertTrue(config["RunAtLoad"])
                self.assertEqual(config["StartInterval"], channels.TICK)


class AfterDownload(unittest.TestCase):
    def test_hook_once_on_success_after_sidecars_not_empty_or_failed(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            movies = [folder / "Video 2026-03-07.mp4", folder / "Second 2026-03-08.mp4"]
            chan = {"channel_id": CHANNEL, "name": "Example", "folder": d}
            command = ["/path/to/catalog-refresh", "arg"]
            settings = {"download_folder": d, "channels": dict(channels.DEFAULTS, release_nfo=True, after_download=command)}
            events = []
            def finish(args, env, **kwargs):
                if args == command:
                    events.append("hook")
                    self.assertEqual(env["VIDEO_CHANNEL_FOLDER"], d)
                    self.assertTrue(all(movie.with_suffix(".nfo").is_file() for movie in movies))
                    self.assertTrue(all(movie.with_name("." + movie.name + ".jpg").is_file() for movie in movies))
                    return argparse.Namespace(returncode=0)
                movie = movies[events.count("video")]
                movie.touch()
                Path(env["VIDEO_RESULT_FILE"]).write_text(str(movie) + "\n")
                events.append("video")
                return argparse.Namespace(returncode=0)
            def artwork(movie, video_id, folder):
                movie.with_name("." + movie.name + ".jpg").write_bytes(b"jpeg")
                events.append("thumbnail")
            with patch.object(channels.subprocess, "run", finish), patch.object(channels, "note"), \
                    patch.object(channels, "save_youtube_thumbnail", artwork), \
                    patch.object(channels, "published_metadata", return_value={}), patch.object(channels, "watch_metadata", return_value={}):
                with redirect_stdout(io.StringIO()):
                    channels.fetch([video(1), video(2)], chan, settings)
                self.assertEqual(events, ["video", "video", "thumbnail", "thumbnail", "hook"])
                channels.after_download(chan, settings, [(video(1), False, [movies[0]])])
                channels.after_download(chan, settings, [])
                self.assertEqual(events.count("hook"), 1)
                # A successful invocation that returned no new file is also a no-op.
                channels.after_download(chan, settings, [(video(1), True, [])])
                self.assertEqual(events.count("hook"), 1)

    def test_failure_never_changes_successful_download(self):
        with tempfile.TemporaryDirectory() as d:
            movie = Path(d) / "Video.mp4"
            movie.touch()
            chan = {"name": "Example", "folder": d}
            settings = {"download_folder": d, "channels": dict(channels.DEFAULTS, after_download=["refresh"])}
            with patch.object(channels.subprocess, "run", side_effect=OSError("offline")), patch.object(channels, "note") as log:
                channels.after_download(chan, settings, [(video(1), True, [movie])])
                log.assert_called_once()
                self.assertTrue(movie.exists())

    def test_batch_hook_failure_is_nonfatal(self):
        settings = {"channels": {"after_batch": ["announce"]}}
        with patch.object(channels.subprocess, "run", side_effect=OSError("offline")) as command, \
                patch.object(channels, "note") as log:
            channels.after_batch(settings, changed=False)
            command.assert_not_called()
            channels.after_batch(settings, changed=True)
            command.assert_called_once()
            log.assert_called_once()



class ReleaseDates(unittest.TestCase):
    def test_release_and_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            movie = Path(d) / "Test 2025-10-01.mp4"
            movie.touch()
            row = {"file": str(movie), "id": "abcd1234567", "title": "A & B"}
            chan = {"channel_id": CHANNEL, "name": "Example <Show>"}
            side = movie.with_suffix(".nfo")
            with patch.object(channels, "published_metadata", return_value={row["id"]: {"date": "2025-10-02", "description": "A & B <show>\n第二行"}}):
                self.assertEqual(channels.release_sidecars(chan, [row]), (1, 0))
                root = channels.ET.parse(side).getroot()
                self.assertEqual(root.findtext("aired"), "2025-10-02")
                self.assertEqual(root.findtext("title"), row["title"])
                self.assertEqual(root.findtext("plot"), "A & B <show>\n第二行")
                self.assertEqual(root.findtext("uniqueid"), row["id"])
                self.assertEqual(root.findtext("datesource"), "youtube_published")
            with patch.object(channels, "published_metadata", return_value={}), patch.object(channels, "watch_metadata", return_value={}):
                self.assertEqual(channels.release_sidecars(chan, [row]), (0, 0))
                side.unlink()
                self.assertEqual(channels.release_sidecars(chan, [row]), (1, 0))
                self.assertEqual(channels.ET.parse(side).findtext("premiered"), "2025-10-01")
                self.assertEqual(channels.ET.parse(side).findtext("datesource"), "youtube_upload_date")

    def test_long_date_template_and_release_fallback(self):
        self.assertEqual(channels.name_template("{channel} - {title} - {date_long}", "Test"),
                         "Test - %(title)s - %(upload_date>%b %-d)s, %(upload_date>%Y)s.%(ext)s")
        with tempfile.TemporaryDirectory() as d:
            movie = Path(d) / "Show - Episode - Jan 5, 2026 [abcd1234567].mp4"
            movie.touch()
            row = {"file": str(movie), "id": "abcd1234567", "title": "Episode"}
            chan = {"channel_id": CHANNEL, "name": "Show"}
            with patch.object(channels, "published_metadata", return_value={}), patch.object(channels, "watch_metadata", return_value={}):
                self.assertEqual(channels.release_sidecars(chan, [row]), (1, 0))
                root = channels.ET.parse(movie.with_suffix(".nfo")).getroot()
                self.assertEqual(root.findtext("aired"), "2026-01-05")
                self.assertEqual(root.findtext("datesource"), "youtube_upload_date")

    def test_future_download_writes_sidecar_only_when_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            movie = Path(d) / "Video 2026-03-07.mp4"
            chan = {"channel_id": CHANNEL, "name": "Example", "folder": d}
            settings = {"download_folder": d, "channels": dict(channels.DEFAULTS)}
            def finish(*args, env, **kwargs):
                movie.touch()
                Path(env["VIDEO_RESULT_FILE"]).write_text(str(movie) + "\n")
                return argparse.Namespace(returncode=0)
            with patch.object(channels.subprocess, "run", finish), patch.object(channels, "save_youtube_thumbnail"), patch.object(channels, "published_metadata", return_value={}), patch.object(channels, "watch_metadata", return_value={}):
                with redirect_stdout(io.StringIO()):
                    channels.fetch([video(1)], chan, settings)
                    self.assertFalse(movie.with_suffix(".nfo").exists())
                    settings["channels"]["release_nfo"] = True
                    channels.fetch([video(1)], chan, settings)
                xml = channels.ET.parse(movie.with_suffix(".nfo"))
                self.assertEqual(xml.findtext("aired"), "2026-03-07")
                self.assertEqual(xml.findtext("showtitle"), "Example")

    def test_watch_publication_date(self):
        page = b'"videoId":"abcdefghijk"<meta itemprop="datePublished" content="2025-12-30T23:40:00-08:00">'
        with patch.object(channels, "urlopen", return_value=io.BytesIO(page)):
            self.assertEqual(channels.watch_metadata("abcdefghijk")["date"], "2025-12-31")
        with patch.object(channels, "urlopen", return_value=io.BytesIO(page)):
            self.assertEqual(channels.watch_metadata("12345678901"), {})

    def test_watch_description_requires_matching_player_video(self):
        player = {"videoDetails": {"videoId": "abcdefghijk", "shortDescription": "A & B\nLine 2"}}
        page = ("var ytInitialPlayerResponse = " + json.dumps(player) + ";").encode()
        with patch.object(channels, "urlopen", return_value=io.BytesIO(page)):
            self.assertEqual(channels.watch_metadata("abcdefghijk")["description"], "A & B\nLine 2")
        page = b'{"videoId":"12345678901"}' + page
        with patch.object(channels, "urlopen", return_value=io.BytesIO(page)):
            self.assertIsNone(channels.watch_metadata("12345678901")["description"])

    def test_description_fallback_and_existing_nfo_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            movie = Path(d) / "Test 2025-10-01.mp4"
            movie.touch()
            row = {"file": str(movie), "id": "abcd1234567", "title": "Example"}
            chan = {"channel_id": CHANNEL, "name": "Example"}
            side = movie.with_suffix(".nfo")
            with patch.object(channels, "published_metadata", return_value={row["id"]: {"date": "2025-10-02"}}), \
                    patch.object(channels, "watch_metadata", return_value={"description": "Text & <tag>\x00\nNext"}) as watch:
                self.assertEqual(channels.release_sidecars(chan, [row]), (1, 0))
                self.assertEqual(channels.ET.parse(side).findtext("plot"), "Text & <tag>\nNext")
                raw = side.read_bytes()
                self.assertEqual(channels.release_sidecars(chan, [row]), (0, 0))
                self.assertEqual(side.read_bytes(), raw)
                self.assertEqual(watch.call_count, 1)
            side.unlink()
            with patch.object(channels, "published_metadata", return_value={}), patch.object(channels, "watch_metadata", return_value={}):
                self.assertEqual(channels.release_sidecars(chan, [row]), (1, 0))
                self.assertIsNone(channels.ET.parse(side).find("plot"))

    def test_utc(self):
        feed = b'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"><entry><yt:videoId>abcd1234567</yt:videoId><published>2026-10-03T22:05:01-07:00</published><media:group><media:description>First &amp; second</media:description></media:group></entry></feed>'
        with patch.object(channels, "urlopen", return_value=io.BytesIO(feed)):
            self.assertEqual(channels.published_metadata(CHANNEL), {"abcd1234567": {"date": "2026-10-04", "description": "First & second"}})


class YouTubeThumbnails(unittest.TestCase):
    def test_fetch_sizes_in_order_without_network(self):
        class Response(io.BytesIO):
            def __init__(self, url, data):
                super().__init__(data)
                self.url = url
            def geturl(self):
                return self.url
        fake = b"\xff\xd8stub"
        requested = []
        def open_(request, timeout):
            requested.append(request.full_url)
            return Response(request.full_url, fake)
        with patch.object(channels, "urlopen", open_), patch.object(channels, "thumbnail_jpeg", side_effect=[None, None, b"jpeg"]) as transform:
            self.assertEqual(channels.youtube_thumbnail("abcd1234567"), b"jpeg")
            self.assertEqual([url.rsplit("/", 1)[1] for url in requested], list(channels.THUMB_SIZES[:3]))
            self.assertEqual(transform.call_count, 3)
            self.assertIsNone(channels.youtube_thumbnail("../bad"))

    def test_saving_only_the_hidden_sidecar_and_keep_fallback_on_failure(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            video = root / "Some title.mp4"
            video.write_bytes(b"video")
            thumb = root / ".Some title.mp4.jpg"
            thumb.write_bytes(b"generated frame")
            with patch.object(channels, "youtube_thumbnail", return_value=None):
                self.assertFalse(channels.save_youtube_thumbnail(video, "abcd1234567", root))
                self.assertEqual(thumb.read_bytes(), b"generated frame")
            with patch.object(channels, "youtube_thumbnail", return_value=b"youtube artwork"):
                self.assertTrue(channels.save_youtube_thumbnail(video, "abcd1234567", root))
                self.assertEqual(thumb.read_bytes(), b"youtube artwork")
                self.assertEqual(video.read_bytes(), b"video")
                self.assertFalse(channels.save_youtube_thumbnail(video, "abcd1234567", root / "other"))
                self.assertFalse(channels.save_youtube_thumbnail(root / "audio.mp3", "abcd1234567", root))
            self.assertEqual(set(root.iterdir()), {video, thumb})

    def test_failure_reasons_do_not_echo_private_error_text(self):
        for raw,expected in [
            ("ERROR: Unable to download video: [Errno 9] Bad file descriptor /private/path","Storage or NAS write failed"),
            ("ERROR: Sign in to confirm your age","YouTube requires age verification"),
            ("ERROR: HTTP Error 429: Too Many Requests","YouTube rate limit (HTTP 429)"),
            ("ERROR: unable to download webpage: timed out","Network connection or timeout"),
            ("ERROR: video has been removed","Video unavailable or removed"),
        ]:
            self.assertEqual(channels.download_failure(raw,1),expected)

    def test_staged_nas_retry_reuses_finished_file(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            folder=root/"NAS"
            chan={"name":"Example","channel_id":CHANNEL,"folder":str(folder)}
            settings={"download_folder":str(folder),"channels":dict(channels.DEFAULTS,stage_downloads=True)}
            calls=[]
            def finish(argv,env,**kw):
                calls.append(argv)
                stage=Path(argv[argv.index("-o")+1])
                movie=stage/"Video.mp4"
                movie.write_bytes(b"finished video")
                Path(env["VIDEO_RESULT_FILE"]).write_text(str(movie)+"\n")
                return argparse.Namespace(returncode=0)
            with patch.dict(os.environ,{"VIDEO_CHANNELS_RUNTIME":str(root/"runtime")}), patch.object(channels.subprocess,"run",finish), patch.object(channels,"save_youtube_thumbnail"):
                with patch.object(channels,"publish_staged",side_effect=OSError("NAS write failed")):
                    result=channels.fetch([video(1)],chan,settings)
                    self.assertFalse(result[0][1])
                result=channels.fetch([video(1)],chan,settings)
                self.assertTrue(result[0][1])
                self.assertEqual(len(calls),1)
                self.assertEqual(result[0][2][0].read_bytes(),b"finished video")
                self.assertTrue((channels.staged_folder(chan,video(1))/"finished.json").exists())

    def test_staged_publication_preserves_existing_and_verifies_close_error(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); source=base/"Video.mp4";source.write_bytes(b"new video")
            folder=base/"NAS";folder.mkdir(); existing=folder/source.name;existing.write_bytes(b"original")
            def close_error(src,dst):
                Path(dst).write_bytes(Path(src).read_bytes())
                raise OSError("NAS close failed")
            with patch.object(channels.shutil,"copyfile",close_error):
                actual=channels.publish_staged(source,folder,"video000001",channels.file_hash(source))
            self.assertNotEqual(actual,existing)
            self.assertEqual(existing.read_bytes(),b"original")
            self.assertEqual(actual.read_bytes(),b"new video")
            self.assertEqual(channels.publish_staged(source,folder,"video000001",channels.file_hash(source)),actual)

    def test_fetch_default_optout_and_failed_download(self):
        with tempfile.TemporaryDirectory() as d:
            movie = Path(d) / "Video.mp4"
            chan = {"name": "Example", "folder": d}
            settings = {"download_folder": d, "channels": dict(channels.DEFAULTS)}
            fail = False
            def finish(*args, env, **kwargs):
                movie.write_bytes(b"video")
                Path(env["VIDEO_RESULT_FILE"]).write_text(str(movie) + "\n")
                return argparse.Namespace(returncode=1 if fail else 0)
            with patch.object(channels.subprocess, "run", finish), patch.object(channels, "save_youtube_thumbnail") as art:
                result = channels.fetch([video(1)], chan, settings)
                self.assertTrue(result[0][1])
                art.assert_called_once_with(movie, "video000001", Path(d))
                art.reset_mock()
                settings["channels"]["youtube_thumbnails"] = False
                channels.fetch([video(1)], chan, settings)
                art.assert_not_called()
                settings["channels"]["youtube_thumbnails"] = True
                fail = True
                channels.fetch([video(1)], chan, settings)
                art.assert_not_called()


if __name__ == "__main__":
    unittest.main()
