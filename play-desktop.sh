#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
source "$project_dir/tools/find-godot.sh"
# Loading the OpenXR vendor extension can abort Godot 4.7.2 on first import.
"$engine" --headless --import --recovery-mode --path "$project_dir" --xr-mode off
exec "$engine" --path "$project_dir" --xr-mode off "$@"
