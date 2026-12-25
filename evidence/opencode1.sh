#!/bin/bash
# Save as opencode1/bin/opencode. OpenCode 1 with its own home folder and no network except this Mac.
O="$(cd "$(dirname "$0")/.." && pwd)" H="$HOME"
export HOME="${XDG_DATA_HOME:?}/home" OPENCODE_DISABLE_MODELS_FETCH=1
mkdir -p "$HOME"
exec /usr/bin/sandbox-exec -p "(version 1)(allow default)(deny network-outbound (remote ip))(allow network-outbound (remote ip \"localhost:*\"))(deny file-write* (subpath \"$H/.opencode\") (subpath \"$H/.config/opencode\") (subpath \"$H/.local/share/opencode\"))" "$O/node_modules/.bin/opencode" "$@"
