#!/usr/bin/env bash
# Make an offline Linux game folder from just the runtime project files.
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")" && pwd)"
source "$root/tools/find-godot.sh"
engine="$(realpath "$(type -P "$engine")")"
cd "$root"
mkdir -p builds
touch builds/.gdignore
stage="$(mktemp -d "$root/builds/.desktop-XXXXXXXX")"
trap 'rm -rf -- "$stage"' EXIT
project="$stage/project"
bundle="$stage/AmritaCampusVR-Linux"
mkdir -p "$project/assets" "$bundle"
cp -r scripts project.godot main.tscn openxr_action_map.tres icon.svg icon.svg.import "$project/"
cp -r assets/environment assets/campus*.glb assets/campus*.glb.import "$project/assets/"
cp -r third_party "$bundle/"
cp "$engine" "$bundle/godot"
cat > "$project/export_presets.cfg" <<'EOF'
[preset.0]
name="Desktop"
platform="Linux"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
[preset.0.options]
binary_format/architecture="x86_64"
EOF
cat > "$stage/notices.gd" <<'EOF'
extends SceneTree
func _initialize() -> void:
	var file := FileAccess.open(OS.get_cmdline_user_args()[0], FileAccess.WRITE)
	file.store_line(Engine.get_license_text())
	file.store_line(JSON.stringify(Engine.get_copyright_info(), "\t"))
	for name in Engine.get_license_info():
		file.store_line(name)
		file.store_line(Engine.get_license_info()[name])
	file.close()
	quit()
EOF
"$engine" --headless --path "$project" --xr-mode off --script "$stage/notices.gd" -- "$bundle/third_party/GODOT_COPYRIGHT.txt"
"$engine" --headless --path "$project" --xr-mode off --import --recovery-mode
"$engine" --headless --path "$project" --xr-mode off --export-pack Desktop "$bundle/campus.pck"
cat > "$bundle/Play.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
base="$(cd -- "$(dirname -- "$0")" && pwd)"
exec "$base/godot" --main-pack "$base/campus.pck" --xr-mode off "$@"
EOF
chmod +x "$bundle/Play.sh"
cat > "$bundle/README.txt" <<'EOF'
Amrita Campus VR  /  Linux x86-64

Keep these files together. Run ./Play.sh to start the desktop walkthrough.
Use WASD or arrow keys and the mouse. Left Ctrl sprints. Q and E turn.
Aim down, hold T and release over a green ring to teleport. R returns to start.
Escape releases the mouse. Click to capture it again. Alt+F4 closes the game.
Use ./Play.sh -- --flat-campus to compare the original flat map.

This folder includes Godot and the game data. The terrain alignment is
approximate. Building gaps were left visible for further editing.
EOF
# Exercise the distributed files outside the source project.
(cd "$stage" && "$bundle/Play.sh" --headless --fixed-fps 60 --quit-after 100) > "$stage/start.log" 2>&1
cat "$stage/start.log"
grep -q 'CAMPUS_READY model=res://assets/campus_terrain.glb colliders=119' "$stage/start.log"
test -s "$bundle/third_party/GODOT_COPYRIGHT.txt"
tar -C "$stage" -czf "$stage/AmritaCampusVR-Linux.tar.gz" AmritaCampusVR-Linux
mkdir -p builds/AmritaCampusVR-Linux
cp -r "$bundle"/. builds/AmritaCampusVR-Linux/
mv "$stage/AmritaCampusVR-Linux.tar.gz" builds/
echo "Ready to play with ./builds/AmritaCampusVR-Linux/Play.sh"
