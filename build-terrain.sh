#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")" && pwd)"
if [[ -n "${BLENDER_BIN:-}" ]]; then
    blender_path="$BLENDER_BIN"
elif type -P blender >/dev/null; then
    blender_path="$(type -P blender)"
else
    blender_path="$HOME/Downloads/blender-5.3.1-linux-x64/blender"
fi
if [[ ! -x "$blender_path" ]]; then
    echo "Set BLENDER_BIN to your Blender executable." >&2
    exit 1
fi
# A background build doesn't need an audio device or an open editor.
export PULSE_SERVER=unix:/no-pulse SDL_AUDIODRIVER=dummy ALSOFT_DRIVERS=null
script="$root/tools/drape_campus.py"
if [[ "${1:-}" == "--validate" ]]; then
    script="$root/tests/validate_terrain.py"
    shift
fi
exec "$blender_path" --background --factory-startup --disable-autoexec -noaudio \
    --python-exit-code 1 --python "$script" -- "$@"
