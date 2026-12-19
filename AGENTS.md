# Storage policy

Use /Volumes/Storage/AI Projects for this project's source, builds, temporary files, test evidence and supported caches. Invoke /Volumes/Storage/AI Projects/tools/storage/external_run.py; read /Volumes/Storage/AI Projects/AGENTS.md for the current policy. Stop if the drive is unavailable; never fall back to internal storage. Credentials and OS-managed data stay in their normal locations.

# This project

Public repository (dsnyder-cloud/video-skill): every commit on main is public. Keep personal paths, real links and settings.local.json out of commits. The skill itself is skill/SKILL.md; run it through ./run. Assistants find it through a small stub: claude-stub.md (Claude Code, ~/.claude/skills/video/SKILL.md) or codex-stub.md (Codex, ~/.codex/skills/video/SKILL.md). Change both stubs together.
