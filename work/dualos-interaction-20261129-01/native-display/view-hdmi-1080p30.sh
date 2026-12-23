#!/bin/sh
# PC viewer only; never starts, stops, or changes either board guest.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec /usr/bin/vlc --one-instance --no-autoscale --zoom=1 --aspect-ratio=16:9 --width=1920 --height=1080 --qt-video-autoresize "$HERE/hdmi-1080p30.xspf"
