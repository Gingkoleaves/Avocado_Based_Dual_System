#!/bin/sh
# Build only the official legacy provider, isolated from the board and shared SDK.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(dirname -- "$here")
work="$root/build/openssl-legacy-3.5.9"
source="$root/downloads/openssl-3.5.9-source-01/extracted/openssl-3.5.9"
test -f "$source/Configure"
test -f "$work/sysroot/usr/include/stdio.h"
mkdir -p "$work/output"
perl_lib=$(readlink -f "$(/usr/bin/perl -MConfig -e 'print $Config{privlib}')")
perl_arch=$(readlink -f "$(/usr/bin/perl -MConfig -e 'print $Config{archlib}')")
perl_crypt=$(readlink -f /lib/x86_64-linux-gnu/libcrypt.so.1)
docker run --rm --network none --cap-drop ALL --user "$(id -u):$(id -g)" \
  --mount type=bind,source=/usr/bin/perl,target=/host-perl/perl,readonly \
  --mount "type=bind,source=$perl_lib,target=/host-perl/lib,readonly" \
  --mount "type=bind,source=$perl_arch,target=/host-perl/arch,readonly" \
  --mount "type=bind,source=$perl_crypt,target=/host-perl/native/libcrypt.so.1,readonly" \
  --mount type=volume,source=avo-9312bed5-5fd3-4dee-851f-190844f5989d,target=/opt/_avocado,readonly \
  --mount "type=bind,source=$source,target=/source,readonly" \
  --mount "type=bind,source=$work/sysroot,target=/sysroot,readonly" \
  --mount "type=bind,source=$work/output,target=/build" \
  --workdir /build --entrypoint /bin/sh \
  docker.io/avocadolinux/sdk@sha256:d2afa0003b495a9ef5c1d324556ce6c0a44a5a5595ea564a2713ae4db30bbb46 \
  -ec '. /opt/_avocado/rubikpi3/sdk/x86_64/environment-setup
       unset CFLAGS CPPFLAGS CXXFLAGS LDFLAGS CROSS_COMPILE PERLLIB
       export PERL=/host-perl/perl PERL5LIB=/host-perl/arch:/host-perl/lib
       export LD_LIBRARY_PATH="/host-perl/native:${LD_LIBRARY_PATH:-}"
       export CC="aarch64-avocado-linux-gcc --sysroot=/sysroot -B/sysroot/usr/lib/aarch64-avocado-linux/15.3.0/"
       export CPP="$CC -E"
       export AR=aarch64-avocado-linux-ar RANLIB=aarch64-avocado-linux-ranlib
       "$PERL" /source/Configure linux-aarch64 shared enable-legacy no-tests \
         --prefix=/usr --openssldir=/usr/lib/ssl-3 --libdir=lib \
         -O2 -march=armv8.2-a+crypto -mbranch-protection=standard \
         -fstack-protector-strong -D_FORTIFY_SOURCE=2
       make -s -j4 build_generated
       make -s -j4 providers/legacy.so'
file "$work/output/providers/legacy.so"
sha256sum "$work/output/providers/legacy.so"
