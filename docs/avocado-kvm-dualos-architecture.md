# Rubik Pi 3 Avocado KVM 双系统实现方案架构说明

## 1. 概述与宿主机环境

本方案在 **Rubik Pi 3（Qualcomm QCS6490）** 上基于 **Avocado OS 2026.79**（Linux 内核 `6.18.52-03016-g143c1172c89b-dirty`，KVM `VHE` 模式）构建离线自启的 **Windows ARM64 + Android ARM64** 双系统虚拟化平台。

- **只读基线保护**：不改写原系统根文件系统模块、UKI、firmware 或 guest 母盘；通过 Avocado 可撤销系统扩展（`sysext` `/var/lib/extensions/` 与 `confext` `/var/lib/confexts/`）及版本化释放目录 `/var/lib/osyx/dualos/releases/<version>`（由 `/var/lib/osyx/dualos/current` 符号链接指向）组织全部运行件。
- **当前固化版本**：`/var/lib/osyx/dualos/releases/20261129-native-04`（对应生成包 `work/dualos-interaction-20261129-01/native-display/package-20261129-08/`），并叠加了 GPU `zap-shader` 禁用补丁与阶段 2 延迟调优 `confext`（`osyx-latency-tune`）。

---

## 2. 系统服务编排与开机链

`osyx-dualos.target` 挂载于 `multi-user.target.wants`，由 Avocado `avocado-ensure-extensions.service` 合并扩展后拉起：

```text
osyx-dualos.target
├── osyx-dualos-driver.service   (oneshot: 校验内核/SHA256 后 insmod lontium-lt9611.ko input_port_b=1)
├── osyx-seatd.service           (exec: 非 root seatd 设备代理，group=osyx-ui)
├── osyx-native-display.service  (notify: 非 root Sway Wayland 合成器 -> msm DRM/DPU -> HDMI)
│     ├── osyx-windows.service   (exec: QEMU 10.0.13 KVM Windows ARM64, QMP :6442, VNC :5911)
│     └── osyx-android.service   (exec: QEMU 10.0.13 KVM Android ARM64, QMP :6441, Serial :6451)
│           └── osyx-android-adb.service (oneshot: 通过本地串口开启 TCP ADB 5555 -> 127.0.0.1:6555)
└── osyx-native-focus.service    (exec: 监听 Sway workspace focus IPC，经 QMP 发送 shift/wake 唤醒键)
```

### 关键底层修复

1. **LT9611 Port B 与低地址休眠保护**：
   - `90-osyx-dualos.conf` 将原 `lontium_lt9611` 加入 modprobe 黑名单；`osyx-dualos-driver.service`（`boot.py driver`）校验内核版本与模块 SHA256/Build ID 后加载带 `input_port_b=1` 参数的候选模块，绝不热卸载正在使用的桥驱动。
   - 离线补丁 `0001-lt9611-preserve-low-i2c-address.patch` 修复 `lt9611_sleep_setup()` 对 `0x39` 设备休眠时跳过 `0x8023`/`0x8157`/`0x8149` 地址覆写。
2. **Adreno GPU EL2 初始化修复（`zap-shader=disabled`）**：
   - `work/gpu-zap-el2-fix-20261207/single-property.diff` 在设备树 `zap-shader` 节点增加 `status = "disabled"`，使 KVM EL2 下宿主机 `msm` / Adreno 渲染节点 `/dev/dri/renderD128` 正常工作（已应用 `osyx-gpu-compositor`、`osyx-qemu-gpu-present` 等 confext 覆盖以启用 GLES2 合成/呈现）。

---

## 3. 显示与输入切换路径

### 3.1 演进阶段
- **V1 方案（`20261128-01`，已归档）**：`work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/app/`（`board_display.py`、`display_core.py`、`display_backends.py`），通过回环 VNC/ADB 取帧直写 `/dev/fb0`（约 2fps），支持鼠标中键与双击 Scroll Lock 切屏。
- **V2 原生显示方案（`20261129-native-04`，当前运行）**：正常画面路径完全脱离 ADB 截图与 VNC 轮询：
  - **Windows**：官方签名 ARM64 `viogpudo` (`virtio-gpu-pci`, `1920x1080`) -> QEMU SDL2/Wayland -> Sway -> `msm` DRM/DPU -> LT9611 Port B -> HDMI (`1920x1080@60Hz`)。
  - **Android**：SurfaceFlinger / ANGLE / SwiftShader -> 定制 `minigbm/gralloc` (`primary02`) -> 定制 `drm_hwcomposer` (RGBA→XRGB 真实像素转换) -> `virtio-gpu-device` (`1920x1080`) -> QEMU SDL2/Wayland（含全屏相对鼠标自动捕获修复 `fullscreen-focus-grab.patch`）-> Sway -> HDMI。

### 3.2 切屏与焦点唤醒
- Sway 配置（`work/dualos-interaction-20261129-01/native-display/sway.conf`）将 Windows 绑定至 Workspace 1（全屏，默认显示）、Android 绑定至 Workspace 2（全屏），并禁用板载物理按键（`gpio-keys`、`pmic_pwrkey`、`pmic_resin`）。
- 2026-12-07 策略收敛（见 `2026-12-07-double-scrolllock-only-design.md`）：**仅保留 700ms 内连续两次释放 `Scroll_Lock` 触发 `swaymsg workspace next`**（由 `double-scrolllock.sh` 通过 `flock` 锁文件与 `/proc/uptime` 单调时间实现），移除鼠标中键及组合键切换绑定。
- 切屏发生后，`native_focus.py` 通过 Sway IPC 捕获 `workspace` `focus` 事件，经 QMP `send-key` 向新焦点 guest 发送 `shift`（Windows）或 `wake`（Android）以唤醒屏幕。

---

## 4. Guest 虚拟化配置详情

| 项目 | Windows ARM64 (`osyx-windows.service`) | Android ARM64 (`osyx-android.service`) |
|---|---|---|
| 机器类型 / 加速 | `virt-6.2,gic-version=3,its=on`, `-accel kvm -cpu host` | `virt-6.2,gic-version=3`, `-accel kvm -cpu host` |
| 内存 / 存储 | `3072 MiB`, `virtio-blk-pci` (`stable-working.qcow2`, `stable-vars.fd`) | `2560 MiB` + 1GiB `zram`, `virtio-blk-device` (`stable-working.qcow2`) |
| 显示前端 | `virtio-gpu-pci` (`1920x1080`), `-display sdl,gl=off,window-close=off -full-screen` | `virtio-gpu-device` (`1920x1080`), 专用 `ui-sdl.so` 模块目录 |
| 输入设备 | `nec-usb-xhci` + `usb-kbd` + `usb-tablet` | `virtio-keyboard-device` + `virtio-mouse-device` (相对坐标) |
| 网络 | `user` NAT + `virtio-net-pci` (NetKVM `oem2.inf`) | `user` NAT + `virtio-net-device` (`hostfwd=tcp:127.0.0.1:6555-:5555`) |
| 控制/调试端口 | QMP `127.0.0.1:6442`, 维护 VNC `127.0.0.1:11` (`5911`) | QMP `127.0.0.1:6441`, 串口 `127.0.0.1:6451`, ADB `127.0.0.1:6555` |
| 关机策略 | QMP `system_powerdown`（超时 `330s`，已禁用休眠） | 串口 `su 0 reboot -p`（超时 `130s`） |

---

## 5. 网络、设置 UI 与延迟优化

1. **网络与认证 (`work/dualos-network-20261128-01/`, `work/dualos-network-settings/`)**：
   - 宿主机补充与 OpenSSL `3.5.9` 匹配的 `legacy.so`（扩展 `/var/lib/extensions/osyx-wifi-crypto`）以恢复 `wpa_supplicant` 所需的 MD4/DES（PEAP/MSCHAPv2）；两台 guest 经 user-mode NAT 共享宿主连接，不持久保存校园网凭据。
   - 提供独立本地 Wi-Fi / 网络设置 Web UI（`server.py`、`network.py`、`index.html`、`app.js`、`style.css`），含会话鉴权、速率限制与 CSRF 保护。
2. **延迟与 CPU 调度优化 (`work/avocado-latency-opt-20261211/`)**：
   - 诊断发现早期静态 3 核绑定（含 1 个 LITTLE 核）导致 QEMU 线程在 `cpu2`/`cpu3` 上发生大量抢占。
   - 通过 `osyx-latency-tune` confext 部署 `osyx-cpu-focus.service`（`cpu_focus.py`）与 `osyx-latency-cpufreq.service`：
     - 订阅 Sway workspace 焦点：前台可见 guest 动态独占大核 + 超大核 **`4-7`**（3×Gold + 1×Prime），后台隐藏 guest 退居 **`1-3`**，`cpu0` 专留宿主中断，Sway 不绑核。
     - `policy4` / `policy7` 切换 `performance` 调频，`policy0` 最低频率提至 `1516800` kHz；动态设置 Sway `output * max_render_time 6`。

---

## 6. 源码与模块目录索引

- **Avocado 项目与 V1 显示/自启/LT9611 补丁构建**：
  - [avocado.yaml](../work/avocado-rubikpi3-kvm-20261124-01/project/avocado.yaml)
  - [boot.py](../work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/autostart-20261128-01/boot.py) / [build_package.py](../work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/autostart-20261128-01/build_package.py) / [test_boot.py](../work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/autostart-20261128-01/test_boot.py)
  - [board_display.py](../work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/app/board_display.py) / [test_display.py](../work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/app/test_display.py)
  - [0001-lt9611-preserve-low-i2c-address.patch](../work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/lt9611-module-build-01/0001-lt9611-preserve-low-i2c-address.patch)
- **V2 原生显示、输入与 Guest 图形/稳定性源码**：
  - [native_units.py](../work/dualos-interaction-20261129-01/native-display/native_units.py) / [native_focus.py](../work/dualos-interaction-20261129-01/native-display/native_focus.py) / [sway.conf](../work/dualos-interaction-20261129-01/native-display/sway.conf) / [double-scrolllock.sh](../work/dualos-interaction-20261129-01/native-display/double-scrolllock.sh)
  - 最新固化解包配置：[package-20261129-08/release/recipe.json](../work/dualos-interaction-20261129-01/native-display/package-20261129-08/release/recipe.json)
  - SDL 全屏焦点修复：[fullscreen-focus-grab.patch](../work/dualos-interaction-20261129-01/native-sdl-build/artifacts/fullscreen-focus-grab.patch)
  - Android HWC / Gralloc / zram 补丁与配置：[hwc-source-build/patches](../work/dualos-interaction-20261129-01/hwc-source-build/patches) / [mapper-source-build/variants/virtio-2d-primary-02/patches](../work/dualos-interaction-20261129-01/mapper-source-build/variants/virtio-2d-primary-02/patches)
- **网络、设置界面、GPU EL2 与延迟调优**：
  - [dualos-network-20261128-01/README.md](../work/dualos-network-20261128-01/README.md) / [dualos-network-settings/server.py](../work/dualos-network-settings/server.py)
  - [single-property.diff](../work/gpu-zap-el2-fix-20261207/single-property.diff)
  - [baseline-diag.md](../work/avocado-latency-opt-20261211/baseline-diag.md) / [cpu_focus.py](../work/avocado-latency-opt-20261211/latency-tune/cpu_focus.py) / [ROLLBACK.md](../work/avocado-latency-opt-20261211/ROLLBACK.md)

---

## 7. 已知边界与回退原则

- **非零拷贝 3D**：宿主机 QEMU 未编译 VirGL/GL 设备支持，`virtio-gpu` 仍走 `sdl,gl=off` 像素拷贝路径；Android SurfaceFlinger 报告 `75.00 Hz` 与 Sway `60.00 Hz` 存在节拍差异。
- **固件偶发 `05c6:900e`**：UEFI EBS/OS 交接阶段偶发进入 900e 下载模式（暖重启更易触发），未在本软件栈中根治；维护重启建议使用 `systemctl poweroff` 后冷启动。
- **NVMe 状态**：当前 Avocado `6.18.52` Linux 下 `1c08000.pcie` 仍未枚举出 `/dev/nvme*`（见 `RUBIKPI3-NVME-STATUS.md`）。
- **回退禁止项**：回退扩展或 `confext` 时，禁止热卸载正在被 DRM 使用的 `lontium_lt9611`，禁止使用 `systemctl revert`（会在 `/etc` overlay 产生 whiteout 遮蔽 confext）。
