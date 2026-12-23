# Rubik Pi 3 Avocado Dual-OS Baseline & Latency Diagnostic

- **Host**: `avocado-rubikpi3` (`Avocado OS 2026.79`, kernel `6.18.52-03016-g143c1172c89b-dirty`, KVM `VHE`, `zap-shader=disabled`)
- **Dual-OS Release**: `/var/lib/osyx/dualos/releases/20261129-native-04`
- **Integrity Verification**: Start `boot_id` == End `boot_id` (`ffd1438e-21c3-4714-8c32-a0a6e1e1674f`), all `osyx-*.service` units remained `NRestarts=0` throughout read-only inspection.

---

## 1. Observed Live Architecture

### Render Path
1. **Host Compositor (`osyx-native-display.service`, PID `2720`, Sway)**:
   - Overridden by `/etc/systemd/system/osyx-native-display.service.d/50-gpu-compositor.conf` (`osyx-gpu-compositor` confext): `WLR_RENDERER=gles2`, `MESA_SHADER_CACHE_DISABLE=true`.
   - Sway links `libEGL_mesa.so.0.0.0`, `libGLESv2.so.2.1.0`, `libgallium-25.0.7-2+deb13u1.so`, `libdril_dri.so` (`msm_dri.so` symlink), and opens `/dev/dri/renderD128` + `/dev/dri/card0`.
   - DRM `plane-0` (`sspp_8`) scans out `1920x1080` `XR24` with modifier `0x500000000000001` (Adreno GPU rendering active).
   - Error in Sway journal: `Unable to clone DRM fd for client fd: Permission denied`.
2. **QEMU Display Backends (`osyx-windows` PID `2741`, `osyx-android` PID `2737`)**:
   - Both run QEMU `10.0.13` with **`-display sdl,gl=off,window-close=off`** and non-virgl `virtio-gpu` (`virtio-gpu-pci` / `virtio-gpu-device`; virgl/GL is not built into QEMU modules).
   - Overridden by `60-gpu-present.conf` (`osyx-qemu-gpu-present` confext): unsets `LIBGL_ALWAYS_SOFTWARE`/`GALLIUM_DRIVER`, sets `SDL_RENDER_DRIVER=opengles2` and `SDL_FRAMEBUFFER_ACCELERATION=opengles2`, and mmaps `renderD128` + `ui-opengl.so` + `ui-sdl.so`.
   - `osyx-windows` **also** runs `-vnc 127.0.0.1:11` (`127.0.0.1:5911`) concurrently.
   - `MESA_SHADER_CACHE_DISABLE=true` is active on **Sway, Windows QEMU, and Android QEMU**.
3. **Android Guest Internal Display Stack**:
   - `ro.hardware.egl=angle`, `ro.hardware.vulkan=pastel` (SwiftShader software Vulkan), `ro.hardware.hwcomposer=drm_gd`, `ro.sf.lcd_density=170`.
   - `dumpsys SurfaceFlinger` reports fake **`75.00 Hz` (`13.33 ms` VSYNC period)**, `app duration: 25.67 ms`, `SF duration: 12.33 ms`, **`GPU missed frame count: 168`** (while Sway outputs `1920x1080@60Hz`).

### Display Chain & Refresh Rate
- Host DRM (`ae01000` DPU rev `0x70020000` -> `ae94000` DSI -> `lt9611` rev `0xe2` -> `HDMI-A-1`): connected to `HJW HDMI TO USB`, active mode **`1920x1080@60.00Hz`** (`allow_tearing: false`, `max_render_time: 0`).

### QEMU vCPU Count & Affinity
- `osyx-cpu-partition` (`50-cpu-partition.conf` on both guests) overrides `-smp 1` -> **`-smp 3`**:
  - **Windows (`2741`)**: `CPUAffinity=3 6 7`, `AllowedCPUs=3,6-7` (1× LITTLE `cap=382` + 1× Gold `cap=889` + 1× Prime `cap=1024`), 19 total threads (`3` vCPUs + QEMU main/SDL/VNC loop + Mesa/GL workers).
  - **Android (`2737`)**: `CPUAffinity=2 4 5`, `AllowedCPUs=2,4-5` (1× LITTLE `cap=382` + 2× Gold `cap=889`), 14 total threads (`3` vCPUs + QEMU main/SDL + Mesa/GL workers).
- **Observed Scheduling Anomaly**: All 3 Android vCPUs (`2752`, `2755`, `2756`) AND Android main/SDL thread (`2737`) were simultaneously scheduled onto **single LITTLE core `cpu2` (`cap=382`)** while `cpu4` and `cpu5` (`cap=889`) were idle; `cpu2` accumulated `43k–81k` involuntary context switches per thread. Similarly Windows main/SDL thread (`2741`) + `vCPU0` (`2751`) executed on LITTLE `cpu3` (`cap=382`, `25k–35k` involuntary context switches).

### CPU Governors & Frequencies
- All 8 cores (`cpu0..7`) use **`schedutil`** (`min 300 MHz` on LITTLE `0..3`, `691.2 MHz` on Gold `4..6`, `806.4 MHz` on Prime `7`). At idle snapshot, `cpu3=940.8 MHz`, `cpu2=1516.8 MHz`, `cpu4..6=1651.2 MHz`, `cpu7=1766.4 MHz`. Thermals ~48–52 °C (no throttling).
- **Host IRQs** (`ufshcd=170k`, `xhci_hcd=42k`, `gpu-irq=11k`, `msm_mdss=599`) all fire exclusively on **`CPU0`**.

### Input Path
- Physical hardware: `PixArt USB Optical Mouse` (`093a:2510`, `event3`) + `Logitech USB Keyboard` (`046d:c31c`, `event4`) on Renesas PCIe0 xHCI (`0000:01:00.0`).
- Host libinput (`swaymsg get_inputs`): `accel_speed: 0.0`, `accel_profile: adaptive`, `repeat_delay: 600`.
- Guest input devices:
  - **Windows**: `usb-tablet` (absolute) + `usb-kbd` attached via **`nec-usb-xhci` (`addr=0x1`)** (emulated USB host controller polling).
  - **Android**: `virtio-mouse-device` (**relative `REL_X/REL_Y`**!) + `virtio-keyboard-device` on `virtio-mmio`.

### Memory & Top Consumers
- Host: `7365 MiB` RAM (`5585 MiB` used, **`97 MiB` free**, **`595 MiB` swapped to `zram0`** / `532 MB` uncompressed -> `120 MB` compressed).
- Windows QEMU: `MemoryCurrent = 4432 MB` (`-m 3072` + QEMU/Mesa/SDL overhead).
- Android QEMU: `MemoryCurrent = 2478 MB` (`-m 2560`). Inside Android: `2410 MiB` (`93 MiB` free), running Firefox (`317 MB`).
- Host idle CPU ~97% idle (`sway`, `qemu` main threads `~5%` each in 2s tick sample).

---

## 2. Suspected Latency Causes (Ranked by Evidence)

1. **[HIGH] `-display sdl,gl=off` + Non-Virgl `virtio-gpu` Double-Copy Pipeline + `MESA_SHADER_CACHE_DISABLE=true`**
   - Guest CPU/SwiftShader renders 1080p frame (`7.9 MiB/frame`), QEMU (`gl=off`) copies pixels in CPU (`pixman`) -> uploads to GLES2 SDL texture -> Wayland -> Sway (`gles2`) -> DPU (`msm`). Adding `-vnc 127.0.0.1:11` on Windows forces an additional VNC framebuffer encoding/dirty-track path. Disabling Mesa shader cache prevents reusing compiled Adreno shaders.
2. **[HIGH] Asymmetric CPU Partitioning (`3` LITTLE+Big CPUs for `14–19` QEMU Threads) & Scheduler Collapse onto `cpu2`/`cpu3`**
   - Pinning QEMU UI/SDL/GLES presentation thread + I/O + 3 vCPUs to 3 asymmetric CPUs where 1 core is LITTLE (`cap=382`) causes QEMU main UI/mouse thread or vCPUs to stall on slow `cpu2`/`cpu3` (`43k–81k` invol ctx switches) instead of isolating the host QEMU UI/SDL/Sway threads on dedicated fast/clean cores and keeping guest vCPUs separate.
   - `schedutil` drops `cpu2`/`cpu3` down to `940 MHz` (`min 300 MHz`) and big cores to `1.65 GHz`, adding DVFS wake-up latency to every mouse move burst.
3. **[HIGH] Windows Emulated `nec-usb-xhci` + `usb-tablet` Polling Instead of VirtIO Input (`virtio-tablet-pci` / `virtio-mouse-pci`)**
   - Emulating an xHCI USB host controller + USB HID interrupt endpoint polling adds periodic QEMU timer overhead and micro-stutter compared to direct `virtio-input` (`virtio-tablet-pci`, which QEMU binary explicitly supports!). Also Android uses relative `virtio-mouse-device` vs tablet semantics.
4. **[MEDIUM-HIGH] Android SurfaceFlinger 75 Hz (`13.33 ms`) vs Sway/HDMI 60 Hz (`16.67 ms`) Beat Mismatch & SwiftShader CPU Overhead**
   - `dumpsys SurfaceFlinger` confirms `75.00 Hz`, `app duration 25.67 ms`, `168 GPU missed frames`, running SwiftShader Vulkan inside ANGLE across 3 virtual CPUs alongside background Firefox while Wayland presents at `60.00 Hz`.
5. **[MEDIUM] Host Memory Saturation (`97 MiB` Free, `595 MiB` ZRAM Swap) + Always-Active Hidden Guest + Sway `max_render_time=0` / DRM Clone Permission Denied**
   - Tight host memory pushes cold QEMU/Mesa pages to zram; Sway logs DRM fd clone denial and uses full VSync queuing (`max_render_time=0`, `allow_tearing=false`), adding 1–2 frames (`16.7–33.3 ms`) compositor buffering; `adaptive` libinput mouse profile also feels sluggish compared to `flat` on 1080p virtual desktops.

---

## 3. Rubik Pi 3 Live Hardware Facts (For Q6A Bao Gap Matrix)

- **NVMe / `pcie@1c08000` Blocker**: **`/dev/nvme*` is NOT present in live Avocado Linux!** Kernel logs `qcom-pcie 1c08000.pcie: Device not found` (`vdda` and `vddpe-3v3` dummy regulator warnings). Requires checking Rubik Pi 3 DT regulators / GPIO power / PERST# or physical M.2 NVMe seating before relying on NVMe for Windows in Task 2B.
- **PCIe0 (`1c00000.pcie`)**: Up at Gen2 x1 (`0000:01:00.0` Renesas `1912:0014` `xhci-pci-renesas`, IOMMU group 12, MEM `0x60300000–0x63ffffff`) — hosts USB hub + mouse/keyboard. (Onboard RTL8168 does not exist; wired/external USB3 hub uses Renesas xHCI).
- **UFS (`1d84000.ufshc`)**: `KM8L9001JM-B624` LUNs `sda` (`114.4G`, `efi`/`persist`/`system_a`/`system_b`/`avocado`), `sde` (`2.5G`, `uefi_a`/`dtb_a`/`hyp_a`/`tz_a`...), `sdg` (`rubikpi_con`, `devcfg_full`, `dtb_con`), `sdh` (`1G`).
- **Wi-Fi (`8804000.mmc`)**: SDIO SDR104 (`brcmfmac`), NOT wired SD card storage.
- **Display**: `ae01000.display-controller` (DPU `0x70020000`) -> `ae94000.dsi` -> `lt9611` (`9-0039`, rev `0xe2`) -> `HDMI-A-1`.
- **Reserved Memory Carveouts (`rubikpi3-live.dtb`)**: `hyp@80000000` (6M), `xbl@80700000` (1M), `smem@80900000` (2M), `adsp@86100000` (40M), `cdsp@88900000` (30M), `video@8a700000` (7M), `cvp@8ae00000` (5M), `zap@8b71a000` (8K), `tz-stat@c0000000` (1M), `tags@c0100000` (18M), `qtee@c1300000` (5M), `trusted-apps@c1800000` (28M), `debug-vm@d0600000` (1M); high RAM extends up to `0x27fffffff`.

---

## 4. Stage 2 Applied (Live Without Guest Restarts)

Persisted via `/var/lib/confexts/osyx-latency-tune/` and `/var/lib/osyx/latency-tune/cpu_focus.py`; rollback procedure documented in [ROLLBACK.md](ROLLBACK.md).

### Changes Applied
1. **Dynamic Focused-Guest CPU Allocation (`osyx-cpu-focus.service`)**:
   - Subscribes to Sway workspace focus events over IPC: gives the active/visible guest **all big + prime cores `4-7`** (`3× Gold 2.4GHz + 1× Prime 2.7GHz`), and parks the hidden background guest on **LITTLE cores `1-3`** (`1.96GHz`), keeping `cpu0` free for host IRQs and leaving Sway/host services unpinned.
   - Resets legacy `CPUAffinity=` drop-in (`70-latency.conf`) and applies runtime `systemctl set-property AllowedCPUs=...` + per-thread `os.sched_setaffinity` on all guest QEMU threads live.
2. **Low-Latency CPUFreq (`osyx-latency-cpufreq.service`)**:
   - `policy4` (cores `4-6`) and `policy7` (core `7`) switched from `schedutil` -> `performance`.
   - `policy0` (cores `0-3`) `scaling_min_freq` raised from `300000` -> `1516800` kHz.
3. **Sway Frame Pacing (`output * max_render_time 6`)**:
   - Applied dynamically over Sway IPC at startup (without editing `osyx.conf` or reloading Sway).

### Before / After Verification (`stage2-before.txt` -> `stage2-after.txt`)
- `boot_id`: `ffd1438e-21c3-4714-8c32-a0a6e1e1674f` (unchanged); all `osyx-*` units `ActiveState=active`, **`NRestarts=0`**, QMP `6441`/`6442` `running`.
- **Workspace 1 (Windows visible)**: `windows_cpuset` `3,6-7` -> **`4-7`** (17/17 threads); `android_cpuset` `2,4-5` -> **`1-3`** (14/14 threads).
- **Workspace switch test (Workspace 2 Android visible -> back to Workspace 1)**: `android` flipped to **`4-7`** and `windows` to **`1-3`** within 3 s, then cleanly back to `windows=4-7` / `android=1-3`.
- **CPUFreq**: `policy0 cur 1516800`, `policy4 cur 2400000`, `policy7 cur 806400 -> 2707200`.
- **Sway `max_render_time`**: `0` -> **`6` ms**.
- **60 s Thermal Check**: All CPU thermal zones `51.2–53.1 °C` (well below `80 °C` ceiling).

### Options Deliberately Not Applied Yet (Require Guest Restart / Image Changes / Further Testing)
- Removing Windows `-vnc 127.0.0.1:11` (requires restarting Windows QEMU).
- Switching Windows `usb-tablet` (emulated `nec-usb-xhci`) -> `virtio-tablet-pci` (requires guest `vioinput` driver + Windows QEMU restart).
- Fixing Android SurfaceFlinger 75 Hz (`13.33 ms`) vs Sway 60 Hz (`16.67 ms`) EDID/VSYNC mismatch (QEMU EDID default; requires Android QEMU/guest tuning).
- Switching guest block `cache=writeback` -> `cache=none` / raw storage (requires QEMU restart).
- Enabling VirGL (`virtio-gpu-gl-*`, zero-copy GPU presentation — current host QEMU binary lacks virgl display/device support).
- Changing Sway libinput `accel_profile` (`adaptive` -> `flat`) in `osyx.conf`.
