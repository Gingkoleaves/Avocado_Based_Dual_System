#!/bin/sh
# Run the given native compositor command on the second release within 700 ms.
set -eu
[ "$#" -gt 0 ] || exit 2
: "${XDG_RUNTIME_DIR:?}"
umask 077
exec 9>"$XDG_RUNTIME_DIR/osyx-scrolllock.lock"
flock -x 9
read -r uptime unused < /proc/uptime
seconds=${uptime%.*}
fraction=${uptime#*.}
now=$((seconds * 100 + 1${fraction} - 100))
state=$XDG_RUNTIME_DIR/osyx-scrolllock.state
last=0
if [ -f "$state" ]; then read -r last < "$state" || last=0; fi
case "$last" in ''|*[!0-9]*|0*) last=0;; esac
if [ "$last" -gt 0 ] && [ "$now" -ge "$last" ] && [ "$((now-last))" -le 70 ]; then
    printf '0\n' > "$state"
    exec "$@"
fi
printf '%s\n' "$now" > "$state"
