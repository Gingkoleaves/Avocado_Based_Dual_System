#!/bin/sh
# RUBIK Pi 3 + Avocado KVM Dual-OS: pre-flight guard, Btrfs snapshot, and safe rollback helper.
# Default mode is DRY-RUN (read-only). Destructive actions require explicit `--apply`.
# Never exports hdmi-runtime LD_LIBRARY_PATH, never rmmod/unbinds lontium_lt9611, never runs `systemctl revert`.
set -eu

ACTION="${1:-check}"
APPLY=0
if [ "${2:-}" = "--apply" ]; then
    APPLY=1
fi

BACKUP_ROOT="/var/lib/osyx/backups/baseline"
DISABLED_ROOT="/var/lib/osyx/disabled-extensions"

warn() { printf '[WARN] %s\n' "$*" >&2; }
info() { printf '[INFO] %s\n' "$*"; }
fail() { printf '[FAIL] %s\n' "$*" >&2; exit 1; }

guard_env() {
    # Guardrail 1: detect unsafe global LD_LIBRARY_PATH pointing at hdmi-runtime (causes BusyBox SIGBUS)
    case "${LD_LIBRARY_PATH:-}" in
        */var/lib/osyx/hdmi-runtime*)
            fail "Unsafe LD_LIBRARY_PATH contains /var/lib/osyx/hdmi-runtime (glibc 2.42 crashes BusyBox with SIGBUS). Unset LD_LIBRARY_PATH first."
            ;;
    esac
}

cmd_check() {
    guard_env
    info "=== RUBIK Pi 3 Avocado Pre-flight Check ==="
    info "Kernel: $(uname -r)"
    if [ -e /dev/kvm ]; then
        info "KVM:    OK (/dev/kvm present -> EL2 active)"
    else
        warn "KVM:    MISSING (/dev/kvm not found -> check UEFI EL2 / Hypervisor Override)"
    fi

    if [ -e /dev/dri/renderD128 ]; then
        info "GPU:    OK (/dev/dri/renderD128 present)"
    else
        warn "GPU:    MISSING (/dev/dri/renderD128 not found -> check zap-shader=disabled / kodiak-el2.dtbo)"
    fi

    ZAP="/sys/firmware/devicetree/base/soc@0/gpu@3d00000/zap-shader/status"
    if [ -r "$ZAP" ]; then
        ZAP_VAL=$(tr -d '\0' < "$ZAP")
        info "DT zap-shader status: $ZAP_VAL"
    else
        info "DT zap-shader status: (no explicit status property -> enabled by default)"
    fi

    info "Storage (/var):"
    df -hT /var | sed 's/^/  /'

    info "Network (eth0):"
    ip -4 -o addr show eth0 2>/dev/null | sed 's/^/  /' || warn "  eth0 has no IPv4 address"
    ip route show default 2>/dev/null | sed 's/^/  /' || true

    info "Active osyx-* units:"
    systemctl list-units 'osyx-*' --no-pager --no-legend 2>/dev/null | sed 's/^/  /' || true

    info "Extensions (/var/lib/extensions & /var/lib/confexts):"
    ls -1 /var/lib/extensions /var/lib/confexts 2>/dev/null | sed 's/^/  /' || true

    if dmesg 2>/dev/null | grep -q 'BTRFS.*csum failed'; then
        warn "BTRFS csum errors detected in dmesg! Avoid hard power-cuts and inspect storage before heavy writes."
    fi
}

cmd_snapshot() {
    guard_env
    TS=$(date +%Y%m%d-%H%M%S 2>/dev/null || echo "manual")
    SNAP_DIR="${BACKUP_ROOT}/${TS}"
    info "=== Safe Baseline Snapshot (dry-run unless --apply) ==="
    info "Target backup dir: $SNAP_DIR"

    for f in \
        /var/lib/osyx/guests/windows/stable-working.qcow2 \
        /var/lib/osyx/guests/windows/stable-vars.fd \
        /var/lib/osyx/guests/android/stable-working.qcow2
    do
        if [ -f "$f" ]; then
            DST="${f%/*}/backup-pre-deploy.${f##*/}"
            info "  reflink: $f -> $DST"
            if [ "$APPLY" -eq 1 ]; then
                if systemctl is-active --quiet osyx-windows.service osyx-android.service 2>/dev/null; then
                    fail "Stop osyx-windows.service and osyx-android.service cleanly before snapshotting live guest disks!"
                fi
                cp --reflink=always "$f" "$DST"
            fi
        fi
    done

    for d in /var/lib/confexts/osyx-wired-ip /var/lib/confexts/osyx-gpu-compositor /var/lib/confexts/osyx-latency-tune; do
        if [ -d "$d" ]; then
            info "  config backup: $d -> $SNAP_DIR/"
            if [ "$APPLY" -eq 1 ]; then
                mkdir -p "$SNAP_DIR"
                cp -a "$d" "$SNAP_DIR/"
            fi
        fi
    done

    if [ "$APPLY" -eq 0 ]; then
        info "DRY-RUN complete. Re-run with: sh $0 snapshot --apply"
    else
        sync
        info "Snapshot complete under $SNAP_DIR (and guest backup-pre-deploy.* reflinks)."
    fi
}

cmd_rollback_stock() {
    guard_env
    info "=== Level-2 Safe Rollback to Stock Avocado OS (dry-run unless --apply) ==="
    info "Guardrails enforced:"
    info "  - Will NOT rmmod/unbind lontium_lt9611"
    info "  - Will NOT run 'systemctl revert' (avoids /etc overlay whiteouts)"
    info "  - Will NOT trigger warm reboot (avoids UEFI 05c6:900e trap)"

    if [ "$APPLY" -eq 0 ]; then
        info "Planned actions:"
        info "  1. systemctl stop osyx-dualos.target osyx-share.service osyx-network-settings.service"
        info "  2. Move /var/lib/extensions/osyx-* and /var/lib/confexts/osyx-* to $DISABLED_ROOT/"
        info "  3. systemctl daemon-reload"
        info "  4. Operator runs 'systemctl poweroff' and cold-boots via [PWR]"
        info "DRY-RUN complete. Re-run with: sh $0 rollback-to-stock --apply"
        return 0
    fi

    systemctl stop osyx-dualos.target osyx-share.service osyx-network-settings.service 2>/dev/null || true
    mkdir -p "$DISABLED_ROOT/extensions" "$DISABLED_ROOT/confexts"
    for p in /var/lib/extensions/osyx-*; do
        [ -e "$p" ] && mv "$p" "$DISABLED_ROOT/extensions/"
    done
    for p in /var/lib/confexts/osyx-*; do
        [ -e "$p" ] && mv "$p" "$DISABLED_ROOT/confexts/"
    done
    systemctl daemon-reload
    sync
    info "Extensions moved to $DISABLED_ROOT (reversible)."
    info "NEXT STEP: Run 'systemctl poweroff', wait for full power-down, then cold-boot with [PWR]."
}

case "$ACTION" in
    check)             cmd_check ;;
    snapshot)          cmd_snapshot ;;
    rollback-to-stock) cmd_rollback_stock ;;
    *)
        printf 'Usage: %s {check|snapshot|rollback-to-stock} [--apply]\n' "$0" >&2
        exit 2
        ;;
esac
