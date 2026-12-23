# Avocado KVM: Wired Ethernet, Latency Tuning & Persistent Shared Storage (2026-12-21)

Verified live on **Thundercomm RUBIK Pi 3** (QCS6490 / SC7280, Avocado OS `2026.79`, Linux `6.18.52`, `systemd-boot` unattended boot default).

## 1. Wired Ethernet (`eth0` DHCP)
- **Hardware**: USB `AX88179B` (`0b95:1790`) natively bound by `cdc_ncm` at `1Gbps` (no USB mode switch needed).
- **Root cause**: `/var/lib/confexts/osyx-wired-ip/etc/systemd/network/10-osyx-wired.network` forced static `192.168.77.2/30` with `DHCP=no`.
- **Fix**: [`network/10-osyx-wired.network`](network/10-osyx-wired.network) switched to `DHCP=yes`, `UseMTU=yes`, `RouteMetric=10` (beats `wlan0` metric `1024`), `ClientIdentifier=mac`.
- **Backup on board**: `/var/lib/osyx/backups/osyx-wired-ip.bak`.
- **Verified (survived reboot)**: `eth0` obtained `<dhcp-ipv4>/17`, `default via <gateway> metric 10`, DHCP-assigned DNS, `ping <lan-host>` `0%` loss (`3.65 ms`), `ping 223.5.5.5` `0%` loss (`5.97 ms`).

## 2. Host Display / Mouse / GPU Latency Tuning
- **Backups on board**: `/var/lib/osyx/backups/kvm-opt-20261221/`.
- **GPU & shader cache**: Confirmed Sway, `osyx-windows`, and `osyx-android` all render on Adreno `/dev/dri/renderD128`. Enabled persistent `mesa_shader_cache_db` via `MESA_SHADER_CACHE_DISABLE=false` in [`latency/50-gpu-compositor.conf`](latency/50-gpu-compositor.conf) (`/var/lib/osyx-native-ui/mesa-cache`) and [`latency/qemu-mesa-cache.dropin.conf`](latency/qemu-mesa-cache.dropin.conf) (`/var/lib/osyx/mesa-cache-qemu` added to both `osyx-windows.service.d/70-latency.conf` and `osyx-android.service.d/70-latency.conf`).
- **Compositor scheduling**: Pinned Sway to `cpu0` (`AllowedCPUs=0`, `Nice=-5`) in [`latency/50-gpu-compositor.conf`](latency/50-gpu-compositor.conf); guests remain on `AllowedCPUs=1-7`.
- **Frame timing & input**:
  - `/var/lib/osyx/latency-tune/cpu_focus.py`: lowered `RENDER_MS = 1` (from `6`; live `HDMI-A-1 max_render_time: 1`).
  - [`latency/sway-osyx.conf`](latency/sway-osyx.conf) (`/var/lib/osyx-native-ui/20261129-01/sway/etc/osyx.conf`): added `output * allow_tearing yes`, `input type:pointer accel_profile adaptive`, `input type:pointer pointer_accel 1.0`, `repeat_delay 220`, `repeat_rate 35`.
- **GPU min freq**: [`latency/osyx-latency-cpufreq.service`](latency/osyx-latency-cpufreq.service) raised `/sys/class/devfreq/3d00000.gpu/min_freq` from `315 MHz` to `550 MHz` (`ExecStop` restores `315 MHz`).
- **Result**: Lower host jitter and much smoother cursor feel (note: temps dropped from `87.6–89.2°C` to `53.5°C` after stabilization). Remaining latency vs Bao stems from guest-side emulation (`usb-tablet` on `nec-usb-xhci intrs=1` in Windows, `osyx-android` idle CPU load, and QEMU `-display sdl,gl=off`).

## 3. Persistent Dual-OS Shared Storage (HTTP Web UI + WebDAV)
Backed by persistent host Btrfs storage (`/dev/sda5` → `/var/lib/osyx/shared`, ~`24 GB` free). Not RAM/shared memory; survives reboots and power loss.

- **Server**: [`share/osyx_share_srv.py`](share/osyx_share_srv.py) → installed at `/var/lib/osyx/share/osyx_share_srv.py`.
  - Runs on `/var/lib/osyx/hdmi-runtime/usr/bin/python3.13 -I` (system `python3` is stripped of `socket`/`base64`).
  - Binds `127.0.0.1:8080` so both QEMU SLIRP guests reach it at **`http://10.0.2.2:8080/`** without exposing the port to the LAN.
  - Supports Web UI + WebDAV (`OPTIONS/GET/HEAD/PUT/MKCOL/DELETE/MOVE/COPY/PROPFIND/PROPPATCH/LOCK/UNLOCK`), `Range` (`206`), `D:getetag`, `Connection: close` (Windows `WebClient` compatibility), UTF-8, traversal protection (`403`), and journald request logging.
- **Systemd unit**: [`share/osyx-share.service`](share/osyx-share.service) → enabled persistently in both `/var/lib/confexts/osyx-latency-tune/etc/systemd/system/` and `/etc/systemd/system/multi-user.target.wants/`. `LD_LIBRARY_PATH` is scoped to Python only (no `ExecStartPre=/bin/mkdir` to avoid BusyBox glibc mismatch).
- **Smoke verified**: `OPTIONS 200`, `PROPFIND 207 (getetag=True)`, `PUT 201`, `GET 200`, `DELETE 204`, `RANGE 206`, `MOVE 201`, `TRAVERSAL 403`.

### Client Setup (Persistent Across Reboots)
- **Windows 11** ([`share/mount-avocado-share.cmd`](share/mount-avocado-share.cmd), also placed in `/var/lib/osyx/shared/mount-avocado-share.cmd`):
  - Run **once as Administrator** to set `BasicAuthLevel=2`, `EnableLinkedConnections=1`, and `WebClient` `start= auto`.
  - Run **without Administrator** (or in a normal cmd) to avoid UAC drive-letter isolation from `explorer.exe`:
    ```cmd
    net use Z: http://10.0.2.2:8080 /persistent:yes
    ```
    (Fallback Explorer UNC path: `\\10.0.2.2@8080\DavWWWRoot`.)
  - Verified mounted as `DavWWWRoot (\\10.0.2.2@8080) (Z:)` under **Network locations** in Windows 11 Explorer.
- **Android 13**:
  - Verified `eth0` (`10.0.2.15/24`) reaches `http://10.0.2.2:8080/` (`HTTP/1.1 200 OK`).
  - Installed open-source **Material Files v1.7.5** (`me.zhanghai.android.files`, SHA256 `2FE900BF43D725B655008D438F5CA46D0DA0F301E3784403B5B96C3FC2DF6E8A`) via `adb -L tcp:5056 -s 127.0.0.1:6555 install -r`.
  - Add storage → **WebDAV**: `HTTP`, host `10.0.2.2`, port `8080`, path `/`, no authentication. Saved inside the Android disk image (`stable-working.qcow2`).

### Notes
- Port `10.0.2.2:8765` is the separate **shared Wi-Fi network settings** panel (`osyx-network-settings.service`), not shared storage; its admin token lives on the board at `/var/lib/osyx/network-settings/private/admin.token` (not committed to Git).
- Observed kernel warning on `/dev/sda5` during testing: `BTRFS warning (device sda5): csum failed ... ino 11355 ... corrupt 267` (likely from prior hard power-cuts; prefer clean shutdowns and audit inode `11355` when convenient).
