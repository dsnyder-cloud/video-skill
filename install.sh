#!/bin/sh
# One-step install: sets up the tools in this folder (first time only), then adds the
# "video" skill to Claude Code (~/.claude/skills) and Codex (~/.codex/skills) if you use them.
# Run it again after moving this folder. Remove the skill by deleting those video folders.
set -eu
cd "$(dirname "$0")"
here="$(pwd -P)"
case "$here" in
  "/Volumes/Storage/AI Projects/"*) echo "This is the maintainer's own copy; its skill files are set up by hand."; exit 0 ;;
esac
[ "$(uname -s)" = Darwin ] || { echo "Sorry: this skill's setup needs a Mac."; exit 2; }
[ "$(uname -m)" = arm64 ] || { echo "Sorry: this skill's setup needs a Mac with Apple silicon (M1 or newer)."; exit 2; }
if [ ! -x ".runtime/env/bin/yt-dlp" ]; then
  echo "Setting up the tools in $here/.runtime (a few minutes, one time)..."
  sh ./bootstrap-mac.sh
fi
added=""
for app in "$HOME/.claude" "$HOME/.codex"; do
  [ -d "$app" ] || continue
  mkdir -p "$app/skills/video"
  cat > "$app/skills/video/SKILL.md" <<STUB
---
name: video
description: Download videos (and Reddit/X photos) from YouTube, Reddit, TikTok, Instagram, X and other video sites, or every video open in Chrome tabs; follow YouTube channels so new videos download by themselves; fetch YouTube transcripts. Use it for any video link. Saves H.264 MP4 files.
---

This is a pointer. The skill is installed in "$here".

1. Read and follow "$here/skill/SKILL.md" and its references/ folder.
2. Run every command through the launcher "$here/run" (it has its own ffmpeg, Node and yt-dlp): "$here/run" URL for downloads, "$here/run" --chrome-tabs for every video open in Chrome, "$here/run" --channels for followed YouTube channels, "$here/run" --tool yt-dlp ... for other yt-dlp commands. Settings (save folder, browser sign-in) are in "$here/settings.json"; personal changes go in "$here/settings.local.json". Reading the browser sign-in needs a run outside any command sandbox.
STUB
  added="$added $app/skills/video"
done
if [ -z "$added" ]; then
  echo "Tools are ready, but no Claude Code or Codex folder was found."
  echo "Tell your AI assistant: read and follow $here/skill/SKILL.md"
else
  echo "Installed the video skill:$added"
  echo "Start a new chat in your AI assistant to use it."
fi
