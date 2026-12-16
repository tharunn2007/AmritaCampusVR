# Sourced by the Bash launchers. An explicit override takes precedence.
if [[ -n "${GODOT_BIN:-}" ]]; then
    engine="$GODOT_BIN"
elif ! engine="$(
    type -P "$HOME/Downloads/Godot_v4.7.2-stable_linux.x86_64" ||
    type -P godot ||
    type -P godot4 ||
    type -P "$HOME/.local/bin/godot"
)"; then
    echo "Godot not found. Extract Godot 4.7.2 in ~/Downloads or set GODOT_BIN to its executable." >&2
    exit 127
fi
