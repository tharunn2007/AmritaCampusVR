#!/usr/bin/env bash
# Test the saved asset AND a fresh native drape, without installing either asset.
set -euo pipefail
ulimit -c 0
root="$(cd -- "$(dirname -- "$0")" && pwd)"
version_required=4.5
case "${1:-}" in
    --installed) version_required="" ;;
    "") ;;
    *) echo 'Usage: ./test-compatibility.sh [--installed]' >&2; exit 2 ;;
esac
mkdir -p "$root/builds/compatibility"
work="$(mktemp -d "$root/builds/.compatibility-XXXXXXXX")"
trap 'rm -rf -- "$work"' EXIT
export PULSE_SERVER=unix:/no-pulse SDL_AUDIODRIVER=dummy ALSOFT_DRIVERS=null
# Default to the source version. Never silently count a newer Blender as 4.5.
if [[ -z "${BLENDER_BIN:-}" ]]; then
    shopt -s nullglob
    choices=("$HOME"/Downloads/blender-4.5.*-linux-x64/blender "$HOME"/Downloads/blender-4.5.*-linux-x64.tar.xz)
    if [[ -z "$version_required" ]]; then
        choices=("$HOME"/Downloads/blender-*-linux-x64/blender)
    fi
    if (( ${#choices[@]} )); then
        BLENDER_BIN="$(printf '%s\n' "${choices[@]}" | sort -V | tail -1)"
    else
        BLENDER_BIN="$(type -P blender || true)"
    fi
fi
if [[ "$BLENDER_BIN" == *.tar.xz && -f "$BLENDER_BIN" ]]; then
    echo "Unpacking $(basename "$BLENDER_BIN") in a temporary folder"
    mkdir "$work/blender"
    tar -xJf "$BLENDER_BIN" --strip-components=1 -C "$work/blender"
    BLENDER_BIN="$work/blender/blender"
fi
if [[ ! -x "$BLENDER_BIN" || -d "$BLENDER_BIN" ]]; then
    echo "Blender $version_required unavailable. Set BLENDER_BIN to its executable or official Linux .tar.xz archive." >&2
    exit 2
fi
BLENDER_BIN="$(realpath "$BLENDER_BIN")"
export BLENDER_BIN
version="$("$BLENDER_BIN" --version | awk '/^Blender [0-9]/{if (!v) v=$2} END {print v}')"
if [[ -z "$version" || ( -n "$version_required" && "$version" != "$version_required".* ) ]]; then
    echo "Expected Blender $version_required, found $version. For other versions use --installed." >&2
    exit 2
fi
source "$root/tools/find-godot.sh"
engine="$(realpath "$(type -P "$engine")")"
out="$(mktemp -d "$root/builds/compatibility/blender-$version-XXXXXXXX")"
echo "Testing Blender $version and Godot $("$engine" --version). Logs in $out"
cd "$root"
sha256sum source/campus.blend source/output_hh.tif assets/campus*.glb > "$out/before.sha256"
run_test() {
    local name="$1" success="$2"
    shift 2
    local log="$out/$name.log"
    if "$@" >"$log" 2>&1 && grep -Fq "$success" "$log"; then
        echo "PASS $name"
    else
        echo "FAIL $name" >&2
        tail -20 "$log" >&2
        return 1
    fi
}
# Opening the provided newer file and building a native file are separate tests.
failed=0
if [[ -f builds/terrain/campus_terrain.blend ]]; then
    sha256sum builds/terrain/campus_terrain.blend >> "$out/before.sha256"
    run_test supplied-blend BLENDER_TERRAIN_TESTS_OK ./build-terrain.sh --validate || failed=1
fi
project="$work/test project"
mkdir -p "$project/source"
cp -r tools tests scripts assets addons project.godot main.tscn openxr_action_map.tres \
    icon.svg icon.svg.import build-terrain.sh "$project/"
cp source/{campus.blend,output_hh.tif,.gdignore} "$project/source/"
cd "$project"
run_test native-drape TERRAIN_READY ./build-terrain.sh
run_test native-validate BLENDER_TERRAIN_TESTS_OK ./build-terrain.sh --validate
run_test glb-roundtrip BLENDER_GLB_ROUNDTRIP_OK "$BLENDER_BIN" -b --factory-startup \
    --disable-autoexec -noaudio --python-exit-code 1 --python tests/validate_glb.py
# Keep a verified 4.5 copy, even if the newer file could not be opened directly.
if [[ "$version" == 4.5.* ]]; then
    cp -r builds/terrain "$out/"
    echo "Native copy at $out/terrain/campus_terrain.blend"
fi
godot=("$engine" --headless --xr-mode off --path "$project")
run_test clean-import 'Godot Engine' "${godot[@]}" --import --recovery-mode
for test in navigation terrain xr_compatibility; do
    case "$test" in
        navigation) token=NAVIGATION_TESTS_OK ;;
        terrain) token=TERRAIN_TESTS_OK ;;
        xr_compatibility) token=SIMULATED_XR_TESTS_OK ;;
    esac
    run_test "$test" "$token" "${godot[@]}" --fixed-fps 60 --script "res://tests/$test.gd"
done
cd "$root"
sha256sum -c "$out/before.sha256"
if (( failed )); then
    echo 'Native rebuild passed. Direct validation of the supplied Blender copy failed.' >&2
    exit 1
fi
echo "COMPATIBILITY_OK Blender $version, Godot headless, simulated XR"
