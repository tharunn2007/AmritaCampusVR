#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
source "$project_dir/tools/find-godot.sh"
exec "$engine" --editor --path "$project_dir" "$@"
