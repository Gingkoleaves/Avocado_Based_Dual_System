# Avocado-Based Dual System (Windows 11 + Android 13 on RUBIK Pi 3)

Dual-OS virtualization prototype running **Windows 11 ARM64** and **Android 13 ARM64** concurrently on **Thundercomm RUBIK Pi 3 (QCS6490 / SC7280, 8 GiB RAM)** using **Avocado OS (KVM/QEMU)**, with native HDMI switching, host GPU compositing, wired Ethernet DHCP, low-latency tuning, and persistent loopback HTTP/WebDAV shared storage.

## Overview

| Component | Details |
| :--- | :--- |
| Hardware | Thundercomm RUBIK Pi 3 (`QCS6490` / `SC7280`, 8 GiB RAM, UFS + M.2 NVMe slot) |
| Host OS | Avocado OS `2026.79` (`linux-qcom 6.18.52-03016-g143c1172c89b-dirty`, KVM `VHE`) |
| Display / Switch | Native Sway/Wayland on Adreno `/dev/dri/renderD128` -> `msm` DPU -> LT9611 -> HDMI `1920x1080@60Hz`; double-tap `Scroll Lock` switches fullscreen workspaces |
| Guests | Windows 11 ARM64 (`virtio-gpu-pci`, `viogpudo`, `1920x1080`) + Android 13 ARM64 (`virtio-gpu-device`, custom `minigbm/gralloc` + `drm_hwcomposer`, `1920x1080`) |
| Host Networking | USB `AX88179B` (`eth0`, `cdc_ncm` DHCP, `RouteMetric=10`) + shared Wi-Fi settings panel (`10.0.2.2:8765`) |
| Shared Storage | `osyx-share.service` on `127.0.0.1:8080` -> guests `http://10.0.2.2:8080/` (Web UI + WebDAV; Windows `Z:` drive & Android Material Files) |

See [docs/avocado-kvm-dualos-architecture.md](docs/avocado-kvm-dualos-architecture.md) for the full architecture walkthrough, and **[docs/BLANK-BOARD-BRINGUP.md](docs/BLANK-BOARD-BRINGUP.md)** for the end-to-end blank-board flashing, button sequences, guardrails, and 4-level rollback handbook.

## Repository Structure

```text
docs/
  BLANK-BOARD-BRINGUP.md               End-to-end blank-board flashing, EDL/PWR buttons & 4-level rollback guide
  avocado-kvm-dualos-architecture.md   Architecture, display/input pipeline, and key milestones
  superpowers/                         Design specs and autostart plans
scripts/
  board-guard.sh                       Dry-run-by-default pre-flight checker, Btrfs snapshot & safe rollback helper
work/
  avocado-rubikpi3-kvm-20261124-01/    Initial Avocado project, HDMI display & LT9611 0x39 patch
  dualos-network-20261128-01/          Networking notes and OpenSSL provider build scripts
  dualos-network-settings/             Shared Wi-Fi network settings web service (port 8765)
  dualos-interaction-20261129-01/      Native Sway display, SDL focus patch, HWC/mapper patches
  gpu-zap-el2-fix-20261207/            Single-property zap-shader EL2/KVM DT diff
  avocado-latency-opt-20261211/        Baseline latency diagnostics and CPU focus tuner
  avocado-eth-opt-share-20261221/      eth0 DHCP, host latency tuning, HTTP/WebDAV shared storage
```

## Reproducibility & Environment Variables

Machine-specific local paths and the board's MAC address have been removed:

- **Android HWC / Mapper rebuild scripts** under `work/dualos-interaction-20261129-01/{hwc-source-build,mapper-source-build}/` read **`ANDROID_USERSPACE_ROOT`** instead of a hardcoded path:
  ```sh
  export ANDROID_USERSPACE_ROOT=/path/to/your/android-userspace-and-ndk
  ```
- **Wired Ethernet DHCP** (`work/avocado-eth-opt-share-20261221/network/10-osyx-wired.network`) matches `Name=eth0` without a hardcoded MAC address (`MACAddress=` is commented out as optional).
- **Large binaries & secrets** (VM `.qcow2` images, SDK tarballs, compiled `.ko`/`.so`, `admin.token`) are excluded via `.gitignore`.

## Upstream Avocado Repositories & Contributions

This project builds on the [avocado-linux](https://github.com/avocado-linux) ecosystem:

- [`avocado-linux/bsp-rubikpi3`](https://github.com/avocado-linux/bsp-rubikpi3) — Board support for RUBIK Pi 3
- [`avocado-linux/vendor-meta-qcom`](https://github.com/avocado-linux/vendor-meta-qcom) — `linux-qcom_6.18.bb` recipe (`SRCREV = 143c1172c89b56ba26b8c9fd7bdc63cb04bb79d0`)
- [`qualcomm-linux/kernel`](https://github.com/qualcomm-linux/kernel) — `6.18.y` kernel source (includes upstream `arch/arm64/boot/dts/qcom/kodiak-el2.dtso`)
- [`avocado-linux/meta-avocado`](https://github.com/avocado-linux/meta-avocado) — Avocado OS Yocto distro layer
- [`avocado-linux/avocado-os`](https://github.com/avocado-linux/avocado-os) — Avocado extension repository (`repo/2026`)

Submitted upstream items from this work:
- **PR** [avocado-linux/vendor-meta-qcom#1](https://github.com/avocado-linux/vendor-meta-qcom/pull/1): `linux-qcom_6.18: preserve LT9611 low I2C address (0x39)`
- **Issue** [avocado-linux/bsp-rubikpi3#7](https://github.com/avocado-linux/bsp-rubikpi3/issues/7): `RUBIK Pi 3 (6.18.52): M.2 NVMe (pcie@1c08000) fails to enumerate`
- **Issue** [avocado-linux/bsp-rubikpi3#8](https://github.com/avocado-linux/bsp-rubikpi3/issues/8): `RFC: Adreno GPU /dev/dri/renderD128 init under KVM EL2 (zap-shader)` (matches upstream `kodiak-el2.dtso`)

## Known Limitations

- Host QEMU uses `-display sdl,gl=off` (no VirGL/3D guest passthrough); Android relies on ANGLE + SwiftShader software Vulkan while Windows uses `viogpudo` 2D over `virtio-gpu-pci`.
- Android SurfaceFlinger reports `75 Hz` VSYNC while Sway outputs `60 Hz`.
- The LT9611 `0x39` address-preservation patch was offline-built and unit-tested against `SRCREV = 143c1172c89b`.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
