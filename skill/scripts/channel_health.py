"""Read-only, aggregate channel status and a chat-friendly PNG.

The subscription state is atomically replaced by channels.py. Reading its saved
snapshot does not take the scheduler's download lock or start any network work.
No channel name, title, private path, identifier, or raw error enters the image.
"""
import fcntl
import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime
from html import escape
from pathlib import Path

DAY = 86400
NAVY, PANEL, WHITE = "#111827", "#1F2937", "#F8FAFC"
MUTED, TEAL, AMBER, BLUE, TRACK = "#CBD5E1", "#2DD4BF", "#FBBF24", "#60A5FA", "#374151"
WIDTH, HEIGHT = 1080, 980


def job_snapshot(api):
    """Launchd receipt, not a probe of the providers."""
    if os.environ.get("VIDEO_CHANNELS_FILE"):
        return {"state": "off (test list)", "staggered": False, "exit": None}
    path = api.agent_file()
    if not path.exists():
        return {"state": "off", "staggered": False, "exit": None}
    import plistlib
    try:
        with path.open("rb") as handle:
            plist = plistlib.load(handle)
        staggered = "--staggered" in plist.get("ProgramArguments", [])
    except (OSError, ValueError, plistlib.InvalidFileException):
        staggered = None
    try:
        job = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{api.LABEL}"],
                             capture_output=True, text=True, timeout=4)
        if job.returncode:
            return {"state": "not loaded", "staggered": staggered, "exit": None}
        exit_match = re.search(r"^\s*last exit code = (-?\d+)\s*$", job.stdout, re.M)
        return {"state": "on", "staggered": staggered,
                "exit": int(exit_match[1]) if exit_match else None}
    except (OSError, subprocess.SubprocessError):
        return {"state": "unknown", "staggered": staggered, "exit": None}


def run_active(runtime):
    """Inspect the existing lock only. Do not create or truncate the lock file."""
    path = runtime / "channels-run.lock"
    if not path.exists():
        return False
    try:
        with path.open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(lock, fcntl.LOCK_UN)
        return False
    except OSError:
        return None


def receipt_counts(path, now):
    """Aggregate local-time hook log receipts over a rolling 24-hour window."""
    result = {"refresh": None, "refresh_errors": None, "notifications": None,
              "notification_errors": None}
    if not path.exists():
        return result
    cutoff = datetime.fromtimestamp(now - DAY)
    latest = datetime.fromtimestamp(now)
    result = {key: 0 for key in result}
    try:
        with path.open(encoding="utf-8", errors="replace") as log:
            for line in log:
                if len(line) < 19 or line[16:18] != "  ":
                    continue
                try:
                    stamp = datetime.strptime(line[:16], "%Y-%m-%d %H:%M")
                except ValueError:
                    continue
                if not cutoff <= stamp <= latest:
                    continue
                message = line[18:]
                for key, prefix in (
                    ("refresh", "Post-download catalog refresh completed for "),
                    ("refresh_errors", "Post-download catalog refresh failed ("),
                    ("refresh_errors", "Post-download catalog refresh unavailable ("),
                    ("notifications", "Post-batch notification completed."),
                    ("notification_errors", "Post-batch notification failed ("),
                    ("notification_errors", "Post-batch notification unavailable ("),
                ):
                    if message.startswith(prefix):
                        result[key] += 1
                        break
    except OSError:
        return {key: None for key in result}
    return result


def summarize(api, data, settings, job, running, receipts, now):
    channels = data.get("channels", {})
    active = {key: chan for key, chan in channels.items() if not chan.get("paused")}
    daily = {key: chan for key, chan in active.items()
             if api.parse_interval(api.opt(chan, settings, "every")) == DAY}
    checked = sum(now - DAY <= (chan.get("last_check") or 0) <= now for chan in daily.values())
    history = [row for chan in channels.values() for row in chan.get("downloaded", [])
               if now - DAY <= (row.get("at") or 0) <= now and row.get("file")]
    failures = api.failure_rows({"channels": channels}, 1)
    escalation = sum(row["attempts"] >= api.REPORT_FAILURES for row in failures)
    due = sum((row.get("retry_after") or 0) <= now
              and row["channel_key"] in active for row in failures)
    checks = [chan["last_check"] for chan in active.values() if chan.get("last_check")]
    latest = max(checks, default=None)
    schedule = data.get("hourly_stagger", {})  # saved, not a simulated/reserved group
    groups = schedule.get("groups", {})
    group_sizes = [sum(groups.get(key) == i for key in daily)
                   for i in range(api.STAGGER_HOURS)]
    group_count = sum(bool(size) for size in group_sizes)
    reserved_at = schedule.get("last_group_at")
    next_group = schedule.get("next_group")
    stale = bool(active and (latest is None or (
        job.get("staggered") is True and reserved_at is not None and now - reserved_at > 2*3600
        and not running)))
    if job["state"] != "on" or stale or job.get("exit") not in (None, 0) or escalation:
        level, color = "Attention", AMBER
    elif failures or receipts.get("refresh_errors") or receipts.get("notification_errors"):
        level, color = "Recovering", AMBER
    elif running:
        level, color = "Working", BLUE
    else:
        level, color = "Healthy", TEAL
    return {
        "status": level, "color": color, "timestamp": datetime.fromtimestamp(now).astimezone().isoformat(),
        "subscriptions": len(channels), "active": len(active), "paused": len(channels)-len(active),
        "saved_24h": len(history), "pending_retries": len(failures), "due_retries": due,
        "escalated_retries": escalation, "daily_active": len(daily), "daily_checked_24h": checked,
        "group_count": group_count, "group_min": min(group_sizes), "group_max": max(group_sizes),
        "group_total": api.STAGGER_HOURS, "grouped": sum(group_sizes),
        "next_group": next_group + 1 if isinstance(next_group, int) and 0 <= next_group < api.STAGGER_HOURS else None,
        "reserved_at": reserved_at, "last_check": latest, "last_exit": job.get("exit"),
        "schedule": job["state"], "staggered": job.get("staggered"), "running": running, "stale": stale,
        "refresh_configured": bool(settings["channels"].get("after_download")),
        "notification_configured": bool(settings["channels"].get("after_batch")),
        "receipts": receipts,
    }


def collect(api, settings):
    path = api.state_file()
    runtime = Path(os.environ.get("VIDEO_CHANNELS_RUNTIME") or api.BASE / ".runtime")
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    now = time.time()
    return summarize(api, data, settings, job_snapshot(api), run_active(runtime),
                     receipt_counts(runtime / "channels.log", now), now)


def render_svg(s):
    """Use only aggregate data and format timestamps locally."""
    elements = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">']
    def rect(x, y, w, h, color, radius=16):
        elements.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"/>')
    def label(x, y, content, size=22, color=WHITE, weight=400, anchor="start"):
        elements.append(f'<text x="{x}" y="{y}" font-family="sans-serif" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{escape(str(content))}</text>')
    def stamp(value):
        return datetime.fromtimestamp(value).strftime("%b %d, %I:%M %p").replace(" 0", " ") if value else "Not recorded"
    def receipt(key, configured):
        value = s["receipts"][key]
        return str(value) if value is not None else ("Unavailable" if configured else "Not configured")

    rect(0, 0, WIDTH, HEIGHT, NAVY, 0)
    label(40, 57, "VIDEO", 47, WHITE, 750)
    label(42, 89, "HEALTH REPORT", 17, MUTED, 600)
    rect(835, 33, 205, 50, PANEL, 25)
    elements.append(f'<circle cx="861" cy="58" r="8" fill="{s["color"]}"/>')
    label(880, 66, s["status"].upper(), 22, s["color"], 700)
    dt = datetime.fromisoformat(s["timestamp"])
    label(1040, 112, dt.strftime("%a, %b %d · %I:%M %p %Z").replace(" 0", " "), 18, MUTED, 400, "end")

    for x, value, heading, sub, clr in [
        (40, s["active"], "ACTIVE CHANNELS", f'{s["paused"]} paused · {s["subscriptions"]} total', BLUE),
        (295, s["saved_24h"], "SAVED · 24 HOURS", "Recorded downloads", TEAL),
        (550, s["pending_retries"], "PENDING RETRIES", f'{s["due_retries"]} eligible now', AMBER if s["pending_retries"] else TEAL),
        (805, s["escalated_retries"], "REPEATED FAILURES", "3+ unsuccessful tries", AMBER if s["escalated_retries"] else TEAL),
    ]:
        rect(x, 140, 235, 160, PANEL)
        label(x+19, 173, heading, 16, MUTED, 600)
        label(x+19, 235, value, 52, clr, 700)
        label(x+19, 274, sub, 17, MUTED)

    rect(40, 320, 1000, 270, PANEL)
    label(64, 361, "SUBSCRIPTION SCHEDULER", 23, WHITE, 650)
    schedule_label = ("Enabled" if s["schedule"] == "on" else
                      {"off": "Off", "not loaded": "Not loaded", "off (test list)": "Test list / off"}.get(s["schedule"], "Unknown"))
    label(1014, 361, schedule_label, 23, TEAL if s["schedule"]=="on" else AMBER, 650, "end")
    if s["staggered"] is True:
        text = f'{s["group_count"]} populated hourly groups · {s["grouped"]} assigned daily channels'
        label(64, 400, text, 22, BLUE, 600)
        group_range = f'{s["group_min"]}–{s["group_max"]} channels per group · one group per hour'
        label(64, 432, group_range, 18, MUTED)
    else:
        label(64, 400, "Ordinary interval scheduling" if s["staggered"] is False else "Schedule mode unavailable", 22, BLUE, 600)
        label(64, 432, "Channel-specific check intervals", 18, MUTED)
    daily = s["daily_active"]
    label(64, 481, "Daily channels checked in the last 24h", 20, MUTED)
    label(1014, 481, f'{s["daily_checked_24h"]} / {daily}' if daily else "N/A", 24, WHITE, 700, "end")
    rect(64, 498, 950, 14, TRACK, 7)
    fraction = s["daily_checked_24h"] / daily if daily else 0
    if fraction:
        rect(64, 498, 950*min(fraction,1), 14, BLUE, 7)
    label(64, 551, "Latest completed channel check", 18, MUTED)
    label(1014, 551, stamp(s["last_check"]), 20, WHITE, 600, "end")

    rect(40, 610, 490, 215, PANEL)
    label(64, 651, "BACKGROUND ACTIVITY", 23, WHITE, 650)
    label(64, 692, "Download/check job", 18, MUTED)
    state = "Running" if s["running"] is True else ("Idle" if s["running"] is False else "Unknown")
    label(506, 692, state, 20, BLUE if s["running"] else WHITE, 600, "end")
    label(64, 730, "Last scheduler exit", 18, MUTED)
    label(506, 730, "OK" if s["last_exit"] == 0 else (f'Code {s["last_exit"]}' if s["last_exit"] is not None else "Not recorded"),
          20, TEAL if s["last_exit"] == 0 else MUTED if s["last_exit"] is None else AMBER, 600, "end")
    if s["staggered"] is True:
        label(64, 768, "Last group reserved", 18, MUTED)
        label(506, 768, stamp(s["reserved_at"]), 20, WHITE, 600, "end")
        label(64, 803, "Next group in rotation", 18, MUTED)
        label(506, 803, str(s["next_group"]) if s["next_group"] is not None else "Not recorded", 20, WHITE, 600, "end")

    rect(550, 610, 490, 215, PANEL)
    label(574, 651, "CATALOG & NOTIFICATIONS", 23, WHITE, 650)
    label(574, 674, "Successful hooks · last 24 hours", 16, MUTED)
    label(574, 711, "Catalog refreshes", 18, MUTED)
    label(1016, 711, receipt("refresh", s["refresh_configured"]), 22, TEAL, 600, "end")
    label(574, 749, "Batch notifications", 18, MUTED)
    label(1016, 749, receipt("notifications", s["notification_configured"]), 22, TEAL, 600, "end")
    label(574, 787, "Hook failures", 18, MUTED)
    errs = [s["receipts"][key] for key in ("refresh_errors", "notification_errors")]
    err = sum(errs) if all(n is not None for n in errs) else None
    label(1016, 787, err if err is not None else "Unavailable", 22, AMBER if err else TEAL if err == 0 else MUTED, 600, "end")

    rect(40, 845, 1000, 88, PANEL)
    if s["schedule"] != "on":
        footer = "Automatic checks are not confirmed enabled."
    elif s["stale"]:
        footer = "Scheduled checking may be delayed; check the scheduler."
    elif s["escalated_retries"]:
        footer = f'{s["escalated_retries"]} repeated download failure(s) need review.'
    elif s["pending_retries"]:
        footer = "Failed downloads remain queued for automatic retry."
    elif s["last_exit"] not in (None, 0):
        footer = "The latest scheduler run ended with an error."
    elif err:
        footer = "Recent catalog/notification hook failures are recorded."
    else:
        footer = "No pending download failures."
    label(64, 882, footer, 23, s["color"], 650)
    label(64, 909, "Saved state & local receipts · no new downloads or remote checks", 17, MUTED)
    label(1040, 957, "VIDEO SKILL", 15, MUTED, 650, "end")
    elements.append("</svg>")
    return "\n".join(elements)


def save_png(svg, output):
    """Render using the bundled ffmpeg/librsvg; atomically publish only a valid PNG."""
    output = Path(output).expanduser()
    if output.suffix.lower() != ".png":
        raise ValueError("Choose a .png output file.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="health-card-", dir=output.parent) as work:
        work = Path(work)
        source, dest = work / "card.svg", work / "card.png"
        source.write_text(svg, encoding="utf-8")
        result = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                                 "-i", str(source), "-frames:v", "1", "-c:v", "png", str(dest)],
                                capture_output=True, timeout=30)
        if result.returncode or not dest.is_file() or dest.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
            raise RuntimeError("The bundled ffmpeg cannot render SVG to PNG. Use a build with librsvg.")
        dest.replace(output)
    return output.resolve()
