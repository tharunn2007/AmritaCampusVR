#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
source "$project_dir/tools/find-godot.sh"
# Uses a project-local editor configuration, preserving your global editor settings.
export XDG_CONFIG_HOME="$project_dir/builds/editor-config"
mkdir -p "$XDG_CONFIG_HOME"
exec "$engine" --headless --path "$project_dir" --export-debug 'Meta Quest' builds/amrita-campus-quest.apk
