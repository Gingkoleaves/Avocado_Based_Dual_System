#!/bin/sh
# Sway runs this only after the Wayland server and configured backends are ready.
set -eu
umask 077
: "${XDG_RUNTIME_DIR:?}" "${WAYLAND_DISPLAY:?}"
printf 'XDG_RUNTIME_DIR=%s\nWAYLAND_DISPLAY=%s\n' "$XDG_RUNTIME_DIR" "$WAYLAND_DISPLAY" > "$XDG_RUNTIME_DIR/guest.env"
exec /usr/bin/systemd-notify --ready
