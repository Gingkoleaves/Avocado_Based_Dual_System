# 空板从零下板与安全部署全流程（RUBIK Pi 3 + Avocado KVM 双系统）

本文档覆盖 **Thundercomm RUBIK Pi 3（QCS6490 / SC7280, 8 GiB RAM）** 从**一块空板（或需重刷的板子）**出发，经外部主机写入 Avocado OS 镜像、硬件按键配合、分阶段部署双系统与外设调优，直到冷启动验收的完整闭环，并内置**防呆门禁**与**四级安全回退通道**。

---

## 0. 安全防呆总则（上板前必读：五条红线）

1. **绝不直接破坏只读基线**：不改写原厂根文件系统内核模块、UKI、firmware 或 guest 母盘；全部新增与覆盖统一通过 Avocado 可撤销目录扩展（`/var/lib/extensions/`、`sysext` 与 `/var/lib/confexts/`、`confext`）以及版本化目录 `/var/lib/osyx/dualos/releases/<ver>`（由 `current` 软链指向）管理。
2. **绝不全局导出 `LD_LIBRARY_PATH=/var/lib/osyx/hdmi-runtime/...`**：该目录为 glibc `2.42` 独立运行时，一旦全局 `export` 或被 BusyBox（如 `/bin/mkdir`、`sh`）继承，会立刻触发 **`SIGBUS (status=7/BUS)`**。仅允许对单条 `python3.13` / `qemu` / `sway` 命令局部传环境变量。
3. **绝不热卸载正在使用的 `lontium_lt9611`**：HDMI 桥被 DRM 占用时禁止 `rmmod` / `unbind`；驱动切换只允许通过 modprobe 黑名单 + 关机冷启动生效。
4. **绝不对 `confext` 覆盖的单元执行 `systemctl revert`**：这会在 `/etc` 临时 overlay 中生成 whiteout 文件遮蔽 `confext`。回退请直接将对应目录移出 `/var/lib/confexts/` 并执行 `systemctl daemon-reload`。
5. **绝不使用暖重启，绝不直接热拔电源**：
   - RUBIK Pi 3 UEFI 在暖重启（`reboot`）时偶发落入 `05c6:900e` 异常下载模式；维护重启一律使用 **`systemctl poweroff` → 冷启动**。
   - `/var` 为 Btrfs，硬拔电源易导致 `BTRFS csum failed` 校验损坏；断电前务必等 `poweroff` 结束（串口出现 `reboot: Power down` 或风扇停转）。

---

## 1. 硬件连线与物理按键配合

### 1.1 推荐接线（防呆检查）

| 接口 | 用途 | 防呆注意事项 |
| :--- | :--- | :--- |
| **12V / 3A Type-C 供电口** | 主板独立供电 | 必须使用 **12V/3A PD 电源**；切勿仅靠电脑 USB 口供电，否则刷机或启动 KVM 时会掉电。 |
| **USB 3.1 Type-C 数据口** | EDL `9008` 刷机 / 主机通讯 | 仅在刷机或调试时连接主机；供电仍由独立 12V 口提供。 |
| **Micro-USB Debug UART** | 宿主机底层串口（CH343，`115200 8N1`） | **强烈建议全程连接**（Linux `/dev/ttyACM*`/`ttyUSB*`，Windows `COMx`）；这是网络/显示异常时的兜底通道。 |
| **千兆网口 (`eth0`)** | 宿主机有线网络（板载 `AX88179B`） | 插网线，配合本仓库 `10-osyx-wired.network` 自动走 DHCP（`RouteMetric=10`）。 |
| **蓝色 USB 3.0 Type-A** | 键鼠 / USB 拓展坞 | 接实体键鼠，用于本地控制双系统与热键切屏。 |
| **HDMI 口（LT9611 Port B）** | 本地 `1920×1080@60Hz` 视频输出 | 接显示器或 1080p 采集卡。 |

### 1.2 实体按键操作表

| 场景 | 按键配合步骤 | 主机/串口预期现象 |
| :--- | :--- | :--- |
| **进入 EDL 9008 刷机模式（方法 A，最稳，适用于空板/救砖）** | 1. 断开 **12V 电源** 与 **Type-C 数据线**<br>2. **按住 `[EDL]` 键不放**<br>3. 插入 **12V 电源**<br>4. 插入 **Type-C 数据线** 连主机<br>5. 保持约 **3 秒**，待主机识别后松开 `[EDL]` | Linux：`lsusb` 出现 **`05c6:9008`**<br>Windows：设备管理器出现 **Qualcomm HS-USB QDLoader 9008**（开源 `qdl` 需绑定 WinUSB 驱动） |
| **进入 EDL 9008（方法 B，已接电双键法）** | 保持 12V 供电 → **同时按住 `[EDL]` + `[PWR]` 超过 3 秒** → 主机识别后松开 | 同上，出现 `05c6:9008` |
| **进入 EDL 9008（方法 C，系统正常时软切）** | 在板端串口/SSH 执行 `reboot edl` | 无需按实体键，直接切入 `05c6:9008` |
| **正常关机后冷启动** | 先执行 `systemctl poweroff` 待完全停机 → 短按 **`[PWR]`**（v02+ 主板重插 12V 亦自动开机） | 串口打印 UEFI → `systemd-boot` → Avocado Linux 登录提示符 |
| **误落入 `05c6:900e` 异常下载态** | **不要继续等待** → 彻底拔掉 12V 电源与 Type-C 数据线 → 静置 3 秒 → 重新冷上电（或按方法 A 进 `9008` 救砖） | 主机 `05c6:900e` 消失，恢复正常开机或 `05c6:9008` |
| **双系统本地切屏热键** | 在 **700 ms 内双击键盘 `Scroll Lock`**（两次释放） | Sway 在 Workspace 1（Windows）↔ Workspace 2（Android）间切换并自动发送唤醒键；板载 `[PWR]`/`gpio-keys` 已在 Sway 中屏蔽 |

---

## 2. Phase 1：从外部主机向空板构建并刷入 Avocado OS（`.img` / UFS）

### 2.1 主机环境准备
- 推荐 **Ubuntu / Debian Linux 主机**（原生 USB 透传 `qdl` 最稳定；Windows 主机也可通过 Thundercomm `QDL.exe` / `Tflash` 刷机，或配合 WSL2 + `usbipd-win`）。
- 安装：
  - Docker（用于运行 `avocado.yaml` 中锁定的 SDK 容器）
  - [`avocado-cli`](https://github.com/avocado-linux/avocado-cli)（本仓库工程锁定 `=1.2.0`）
  - [`qdl`](https://github.com/linux-msm/qdl)（或 Thundercomm 官方 RUBIK Pi 3 QDL/Tflash 工具）

### 2.2 拉取并构建 Avocado OS 底包
```bash
git clone https://github.com/Gingkoleaves/Avocado_Based_Dual_System.git
cd Avocado_Based_Dual_System/work/avocado-rubikpi3-kvm-20261124-01/project

# 1. 拉取 SDK 工具链与 rubikpi3 BSP 包源
avocado install

# 2. 组装 Avocado OS 镜像与扩展
avocado build

# 3. 【防呆门禁】先做 dry-run 检查配置与刷机守卫，不写入设备
avocado provision --dry-run
```

### 2.3 按键进 EDL `9008` 并写入 UFS
1. 按 **§1.2 方法 A** 将空板送入 **EDL 9008** 模式。
2. **【防呆门禁】刷机前必须核验 USB VID:PID**：
   ```bash
   lsusb | grep -i 05c6:
   # 必须看到 05c6:9008！
   # 若看到 05c6:900e，严禁继续刷机，先断电重按 [EDL] 进入 9008。
   ```
3. 执行刷写（二选一）：
   - **方式 A（Avocado CLI 自动下发）**：
     ```bash
     avocado provision
     ```
   - **方式 B（使用 `qdl` 直接写入含 `.img` / `rawprogram*.xml` / `patch*.xml` 的导出镜像目录）**：
     ```bash
     # Linux 主机
     qdl --storage ufs prog_firehose_ddr.elf rawprogram*.xml patch*.xml

     # Windows 主机（CMD，需按官方工具要求装好驱动）
     # QDL.exe prog_firehose_ddr.elf rawprogram0.xml rawprogram1.xml ... patch0.xml ...
     ```
   > **刷机中防呆**：出现写盘进度后**严禁触碰 12V 电源线和 Type-C 线**；等待工具打印完成并自动退出后，先拔除 Type-C 数据线，再断电重插 / 短按 `[PWR]` 冷启动。

### 2.4 空板首次冷启动验收（接 Micro-USB 串口 `115200 8N1`）
串口登录 `root` 后，先执行**基线门禁检查**（也可直接把本仓库 [`scripts/board-guard.sh`](../scripts/board-guard.sh) 拷到板端运行 `sh board-guard.sh check`）：
```sh
uname -r                  # 核对内核（参考基线：6.18.52-03016-g143c1172c89b-dirty）
ls -l /dev/kvm            # 必须存在（确认运行在 EL2 / KVM 模式）
df -hT /var               # 确认为 btrfs 且剩余空间充足（建议 >= 40 GB 放双 guest 镜像）
systemctl is-system-running
```

---

## 3. Phase 2：建立安全回退快照（部署任何双系统组件之前必做）

在改动任何板端配置前，先留好三道安全防线：

1. **确认双重维护通道**：Micro-USB 串口可登录 + SSH（`avocado-ext-sshd-dev`）正常。
2. **保留原厂 `systemd-boot` 兜底项与原厂 DTB**：
   - 如需调整 DTB（例如 Phase 3 的 EL2 `zap-shader` 覆盖），**绝不覆盖原厂 DTB 文件**，始终保留原厂文件副本（如 `combined-dtb.orig.dtb`）及 `systemd-boot` 菜单里的原始基线启动项（建议 `loader.conf` 保留 `timeout 3` 方便串口选单回退）。
3. **建立配置备份与 Btrfs 零开销 reflink 恢复点**：
   将 [`scripts/board-guard.sh`](../scripts/board-guard.sh) 传到板端并运行快照（默认 dry-run，加 `--apply` 才会写入）：
   ```sh
   sh board-guard.sh snapshot          # 预览将要备份的项目
   sh board-guard.sh snapshot --apply  # 实际创建配置备份与 guest qcow2 reflink 快照
   ```

---

## 4. Phase 3：分阶段部署双系统、低延迟调优与共享存储

> **关于未入 Git 的外部大文件**：受体积与版权限制，本仓库不含 Windows/Android `.qcow2` 磁盘镜像、UEFI `AAVMF_CODE.fd` 及预编译 ARM64 runtime（`python3.13` / `qemu-system-aarch64` / `sway`）。部署前请先备妥并放到板端 `/var/lib/osyx/` 对应路径（完整路径见 [`recipe.json`](../work/dualos-interaction-20261129-01/native-display/package-20261129-08/release/recipe.json) 与 [`avocado-kvm-dualos-architecture.md`](avocado-kvm-dualos-architecture.md)）。
> 如需自行重编 Android 定制 HWC / Mapper，请先导出 `ANDROID_USERSPACE_ROOT` 环境变量：
> ```bash
> export ANDROID_USERSPACE_ROOT=/path/to/your/android-userspace-and-ndk
> ```

建议**严格按 A → E 顺序逐级部署，每一步先过门禁再做下一步**：

### Stage A：KVM EL2 下启用宿主机 GPU（`zap-shader=disabled`）
- 在 KVM/EL2 启动模式下，需叠加高通官方 `kodiak-el2.dtso` 或仅在副本 DTB 上应用 [`work/gpu-zap-el2-fix-20261207/single-property.diff`](../work/gpu-zap-el2-fix-20261207/single-property.diff)（对 `gpu@3d00000/zap-shader` 增加 `status = "disabled";`）。
- **正常关机冷启动后门禁**：
  ```sh
  tr -d '\0' < /sys/firmware/devicetree/base/soc@0/gpu@3d00000/zap-shader/status; echo
  # 期望输出：disabled
  ls -l /dev/dri/card0 /dev/dri/renderD128
  ```

### Stage B：部署 LT9611 驱动保护 + V2 原生显示双系统扩展
1. 如需离线重编 LT9611 `0x39` 低地址保护模块，在主机执行：
   ```bash
   sh work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/lt9611-module-build-01/tools/rebuild-existing.sh
   ```
   （详细 SHA256 与 ABI 核验见对应目录 `README.md`。）
2. 将发布目录（参考 [`work/dualos-interaction-20261129-01/native-display/package-20261129-08/`](../work/dualos-interaction-20261129-01/native-display/package-20261129-08/)）部署到板端：
   - 版本目录：`/var/lib/osyx/dualos/releases/<ver>/`（并建立软链 `/var/lib/osyx/dualos/current -> releases/<ver>`）
   - 可撤销系统扩展：`/var/lib/extensions/osyx-dualos/`（含 `modprobe.d/90-osyx-dualos.conf` 黑名单与 `osyx-dualos.target` 服务单元）
   - **防呆验证**：先核对 `manifest.json` 全部 SHA256 一致；初次上线可先不放 `multi-user.target.wants/osyx-dualos.target` 软链，手动 `systemctl start osyx-dualos.target` 确认无异常重启、串口畅通、HDMI 出图后，再启用开机自启。

### Stage C：启用有线网络 DHCP 与可选 Wi-Fi 设置面板
1. **有线网 DHCP（`eth0`）**：
   将 [`work/avocado-eth-opt-share-20261221/network/10-osyx-wired.network`](../work/avocado-eth-opt-share-20261221/network/10-osyx-wired.network) 放入 `/var/lib/confexts/osyx-wired-ip/etc/systemd/network/10-osyx-wired.network`（同时同步 `/etc/systemd/network/` 立即生效）：
   ```sh
   networkctl reload && networkctl reconfigure eth0
   ip -4 addr show eth0; ip route show default
   # 门禁：拿到 DHCP IP 且默认路由 metric 10 优于 wlan0
   ```
2. **可选本地 Wi-Fi 设置面板（`10.0.2.2:8765`）**：
   [`work/dualos-network-settings/deploy.py`](../work/dualos-network-settings/deploy.py) **自带防呆**：不加 `--apply` 仅校验压缩包而不连板端。
   ```bash
   python3 work/dualos-network-settings/deploy.py <package-dir> --host root@<board-ip>          # dry-run 校验
   python3 work/dualos-network-settings/deploy.py <package-dir> --host root@<board-ip> --apply  # 显式安装
   ```
   管理口令自动生成在板端 `/var/lib/osyx/network-settings/private/admin.token`（权限 `0600`，严禁入库）。

### Stage D：低延迟与外设调优（GPU / Sway / CPU / Shader Cache）
部署 [`work/avocado-eth-opt-share-20261221/latency/`](../work/avocado-eth-opt-share-20261221/latency/) 与 [`work/avocado-latency-opt-20261211/latency-tune/cpu_focus.py`](../work/avocado-latency-opt-20261211/latency-tune/cpu_focus.py)（`RENDER_MS = 1`）：
- `50-gpu-compositor.conf` → `/var/lib/confexts/osyx-gpu-compositor/etc/systemd/system/osyx-native-display.service.d/`（Sway 绑核 `cpu0`、`Nice=-5`、开启 `mesa_shader_cache_db`）
- `osyx-latency-cpufreq.service` → `/var/lib/confexts/osyx-latency-tune/etc/systemd/system/`（大核 `performance`、GPU `min_freq` 提至 `550 MHz`）
- `qemu-mesa-cache.dropin.conf` 内容追加至 `osyx-windows.service.d/70-latency.conf` 与 `osyx-android.service.d/70-latency.conf`
- `sway-osyx.conf` → `/var/lib/osyx-native-ui/20261129-01/sway/etc/osyx.conf`（`allow_tearing yes`、`adaptive/1.0` 指针加速）
- 创建持久化缓存目录并核对属主：
  ```sh
  install -d -m 700 -o osyx-ui -g osyx-ui /var/lib/osyx-native-ui/mesa-cache
  install -d -m 700 -o root    -g root    /var/lib/osyx/mesa-cache-qemu
  ```

### Stage E：部署轻量持久化双系统共享存储（HTTP Web UI + WebDAV）
部署 [`work/avocado-eth-opt-share-20261221/share/`](../work/avocado-eth-opt-share-20261221/share/)：
1. 服务端放置：
   - `osyx_share_srv.py` → `/var/lib/osyx/share/osyx_share_srv.py`
   - `osyx-share.service` → `/var/lib/confexts/osyx-latency-tune/etc/systemd/system/osyx-share.service` 与 `/etc/systemd/system/`，并在 `multi-user.target.wants/` 建立软链
   - `mount-avocado-share.cmd` → `/var/lib/osyx/shared/mount-avocado-share.cmd`
2. 启动并做本地自检（仅监听 `127.0.0.1:8080`，不暴露局域网）：
   ```sh
   systemctl daemon-reload
   systemctl enable --now osyx-share.service
   systemctl is-active osyx-share.service
   ```
3. 双端持久化客户端配置：
   - **Windows 11**：浏览器打开 `http://10.0.2.2:8080/` 下载 `mount-avocado-share.cmd` → 先**右键以管理员运行一次**（启用 `BasicAuthLevel=2`、`EnableLinkedConnections=1` 与 `WebClient` 自启）→ 再**普通双击（非管理员）运行一次**（避免 UAC 隔离 `explorer.exe` 盘符），即可在“此电脑”看到持久化的 **`Z:`** 盘（备用地址栏路径：`\\10.0.2.2@8080\DavWWWRoot`）。
   - **Android 13**：安装开源 **Material Files**（`me.zhanghai.android.files`）→ 菜单 `☰` → 添加存储 → **WebDAV** → 协议 `HTTP`、主机 `10.0.2.2`、端口 `8080`、路径 `/`、无认证。

---

## 5. Phase 4：零干预冷启动终验清单

完成以上步骤后，执行 `systemctl poweroff`，待彻底关机后**断电重插 / 短按 `[PWR]`** 进行无干预冷启动，逐项核验：

- [ ] **核心服务全绿**：`osyx-dualos.target`、`osyx-dualos-driver`、`osyx-seatd`、`osyx-native-display`、`osyx-windows`、`osyx-android`、`osyx-android-adb`、`osyx-native-focus`、`osyx-cpu-focus`、`osyx-latency-cpufreq`、`osyx-share` 均为 `active`。
- [ ] **有线网络就绪**：`eth0` 获取 DHCP IP，`metric 10` 为默认出口，双 guest 均能正常访问网络。
- [ ] **显示与切屏正常**：HDMI 输出 `1920×1080@60Hz`（默认 Windows 11），700 ms 内双击 `Scroll Lock` 流畅切至 Android 13 并可切回，实体键鼠响应正常。
- [ ] **共享存储互通**：在 Windows `Z:` 盘写入测试文件，Android Material Files 实时可见且可读写，重启后文件仍存在（位于宿主 Btrfs `/var/lib/osyx/shared`）。
- [ ] **温控与健康**：串口无 `BTRFS csum failed` 新报错，SoC 温度稳定（无持续 >85°C 过热告警）。

---

## 6. Phase 5：四级安全回退通道（故障应急手册）

按影响面从最小到最大，优先用低级别回退，**切勿跳过门禁盲目操作**：

### Level 1：仅回退单个功能（保持双系统运行）
- **回退低延迟调优**：严格按 [`work/avocado-latency-opt-20261211/ROLLBACK.md`](../work/avocado-latency-opt-20261211/ROLLBACK.md) 执行（禁用 `systemctl revert`）。
- **停用共享存储**：`systemctl disable --now osyx-share.service`，移除 `osyx-share.service` 软链。
- **恢复原网络配置**：从 `/var/lib/osyx/backups/baseline/osyx-wired-ip` 拷回后 `networkctl reload && networkctl reconfigure eth0`。

### Level 2：一键安全退回纯净 Avocado OS 基线（保留串口/SSH，绝不热卸载桥）
直接运行防呆脚本（默认 dry-run，加 `--apply` 执行）：
```sh
sh board-guard.sh rollback-to-stock          # 先预览
sh board-guard.sh rollback-to-stock --apply  # 停止双系统 -> 移出全部 osyx-* 扩展/confext -> 提示正常关机冷启
```
执行完成后按提示运行 **`systemctl poweroff`** 再冷启动，系统即恢复纯净原厂 Avocado OS，所有文件仍安全保存在 `/var/lib/osyx/disabled-extensions/`，随时可迁回。

### Level 3：回退 Release 版本或恢复 Guest 镜像
- **切回旧版双系统发布包**：
  ```sh
  systemctl stop osyx-dualos.target
  ln -sfn /var/lib/osyx/dualos/releases/<prev-version> /var/lib/osyx/dualos/current
  systemctl start osyx-dualos.target
  ```
- **从 Btrfs reflink 快照恢复损坏的 Guest 磁盘**：
  ```sh
  systemctl stop osyx-windows.service   # 或 osyx-android.service
  cp --reflink=always /var/lib/osyx/guests/windows/backup-pre-deploy.qcow2 \
                      /var/lib/osyx/guests/windows/stable-working.qcow2
  cp --reflink=always /var/lib/osyx/guests/windows/backup-pre-deploy-vars.fd \
                      /var/lib/osyx/guests/windows/stable-vars.fd
  systemctl start osyx-windows.service
  ```

### Level 4：终极硬件救砖（系统无法启动 / 误改 DTB 进不了终端 / 落入 `05c6:900e`）
1. 若 `systemd-boot` 菜单仍可见：通过 Micro-USB 串口选回**原厂 Avocado 基线启动项**，进入终端后执行 **Level 2**。
2. 若完全无法进入 bootloader 或落入 `05c6:900e`：
   - 彻底拔掉 **12V 电源** 与 **Type-C 数据线**；
   - 按 **§1.2 方法 A** 按住 **`[EDL]`** 上电并插数据线进入 **`05c6:9008`**；
   - 核验主机看到 `05c6:9008` 后，重新执行 **§2.3** `avocado provision` / `qdl` 重刷 UFS。
