#!/bin/sh
# Rebuild within the already-prepared host workspace. No board deployment.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
kernel="$root/kernel-package/usr/lib/modules/6.18.52-03016-g143c1172c89b-dirty/build"
test -x "$kernel/scripts/basic/fixdep"
test -x "$kernel/scripts/mod/modpost"
sha256sum -c "$root/logs/kernel-inputs-before.sha256"
case "${1:-all}" in
    baseline|candidate) variants=$1 ;;
    all) variants='baseline candidate' ;;
    *) printf 'Usage: %s [baseline|candidate|all]\n' "$0" >&2; exit 2 ;;
esac
for variant in $variants; do
    make -C "$kernel" ARCH=arm64 \
        CROSS_COMPILE="$root/tools/aarch64-avocado-linux-" \
        HOSTCC=gcc HOSTCXX=g++ M="$root/build/$variant" \
        KCFLAGS='-fmacro-prefix-map=lontium-lt9611.c=/usr/src/kernel/drivers/gpu/drm/bridge/lontium-lt9611.c' \
        V=1 modules
done
sha256sum -c "$root/logs/kernel-inputs-before.sha256"
printf '%s\n' 'Build outputs are under build/. Packaged artifacts were not overwritten.'
