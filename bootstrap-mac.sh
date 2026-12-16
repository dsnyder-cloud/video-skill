#!/bin/sh
# Builds .runtime/ (ffmpeg, Node, yt-dlp) inside this folder. Nothing goes in the home folder.
set -eu
cd "$(dirname "$0")"
[ "$(uname -sm)" = "Darwin arm64" ] || exit 2
if [ "$PWD" = "/Volumes/Storage/AI Projects/projects/video-skill" ]; then
  python3 -B "../../tools/storage/external_run.py" status >/dev/null
fi
[ ! -e .runtime/env ] || { echo 'Existing environment preserved'; exit 1; }
mkdir -p .runtime/tmp .runtime/bin
export TMPDIR="$PWD/.runtime/tmp" MAMBA_ROOT_PREFIX="$PWD/.runtime/mamba" XDG_CACHE_HOME="$PWD/.runtime/tmp" PIP_CACHE_DIR="$PWD/.runtime/tmp/pip"
curl -fsSL --retry 2 https://micro.mamba.pm/api/micromamba/osx-arm64/latest -o "$TMPDIR/mamba.tar.bz2"
tar -xjf "$TMPDIR/mamba.tar.bz2" -C .runtime bin/micromamba
.runtime/bin/micromamba --no-rc create -y -p "$PWD/.runtime/env" -f environment.yml
rm -rf "$TMPDIR"/* .runtime/mamba/pkgs
./run --doctor
