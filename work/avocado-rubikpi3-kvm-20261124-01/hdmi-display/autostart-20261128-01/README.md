# Rubik Pi 3：板端离线自启与鼠标切屏

## 目标与默认行为

板端上电后由 systemd 完成：校验并加载 LT9611 Port B 修复模块 → 启动两个独立 KVM guest → 在板端建立 Android ADB 画面通道 → 输出 HDMI。启动不依赖 SSH、维护网线、主机脚本或外网。

- 默认显示 Windows。未增加 Windows 自动登录，也未把 Windows 密码部署到板端。
- **单击接在板子上的鼠标中键切换来源**；中键不再传给 guest。左右键和滚轮保留。
- 原双击 Scroll Lock 仍保留。板载 PWR/RESET 不参与切屏。
- 选中来源会在板端唤醒它；唤醒不等于解锁或登录。
- HDMI 模式为 1080p60；当前软件画面仍约 2fps，不是 GPU 直通。

## 持久安装布局

- `/var/lib/extensions/osyx-dualos`：目录式系统扩展，含 modprobe 黑名单、systemd 单元和 multi-user.target.wants 链接。
- `/var/lib/osyx/dualos/releases/20261128-01`：固定版本脚本、显示前端、配方和候选模块。
- `/var/lib/osyx/dualos/current`：当前运行版本。
- `/var/lib/osyx/hdmi-runtime`、`/var/lib/osyx/guest-tools/debian-arm64-runtime`：复用已有私有依赖，不依赖主机安装。
- guest 仍使用 `/var/lib/osyx/guests/{windows,android}/working.qcow2`；母盘只读。

原系统模块、设备树、UKI 和固件均不替换。扩展黑名单在 BSP 同次 /usr 合并时阻止旧模块自动加载，驱动服务只接受固定内核 `6.18.52-03016-g143c1172c89b-dirty` 和固定模块哈希；检测到别的已加载桥时失败并要求冷启动，绝不热卸载。

## 服务

- `osyx-dualos.target`：整体启动/停止入口。
- `osyx-dualos-driver.service`：修复驱动准备。
- `osyx-windows.service`、`osyx-android.service`：独立前台 QEMU。按常驻演示设备运行，guest 正常退出也自动拉起，避免原 `-no-reboot` 配方在 guest 重启时让它永久停机；因此 guest 内“关机”也会重新启动。维护停机应使用 `systemctl stop osyx-dualos.target` 或停止对应 guest 服务，显式 stop 不自动拉起。
- `osyx-android-adb.service`：通过 Android 自带调试串口在板端恢复 TCP ADB，等待启动完成。
- `osyx-display.service`：HDMI 前端与实体输入；不等待 Android 就能显示 Windows。

板端诊断：
```bash
systemctl status osyx-dualos.target osyx-windows.service osyx-android.service osyx-android-adb.service osyx-display.service
```
```bash
journalctl -b -u osyx-dualos-driver -u osyx-windows -u osyx-android -u osyx-android-adb -u osyx-display
```

QMP、VNC、ADB 只在板端回环监听。原主机 `goal-20261128-01/displayctl.py` 在维护 SSH 隧道存在时仍可使用，但不是启动或切屏依赖。

## 存档与回退

改造前实现：项目 `archives/20261128-dualos-hdmi-verified`，含源文件/模块/配方/证据及逐文件 SHA256。

覆盖盘/NVRAM 离线恢复点：`/var/lib/osyx/dualos/backups/pre-autostart-86aee679`；具体完成状态和校验和以该目录 `receipt.json` 为准。恢复副本应放回 receipt 记录的原路径，不能直接把归档目录中的 qcow2 当作新启动盘（它保留原 backing chain）。未自动恢复或覆盖任何运行数据。

回退自启机制不等于回滚 guest 磁盘：维护时先停止 target，再把 `/var/lib/extensions/osyx-dualos` 移出扩展发现目录，正常关机后冷启动。当前启动用于测试的 `/run/systemd/system/osyx-*` 链接在冷启动时消失。不要在显示桥仍被 DRM 使用时卸载驱动，也不要用 /usr overlay 中的临时修改冒充持久安装。

## 验收与限制

- 主机回归：显示/输入 33 项、自启逻辑 13 项通过，包含 Android 启动早期 ADB 超时后继续等待的回归。原生命令不继承私有 Python 库路径，避免 Avocado 与私有 Debian libc 混用；显示预启动清理也由匹配的私有 Python 执行。
- 修正后当前启动中的五个服务均已达到 active/success；Windows 与 Android 同时 KVM 运行，实际 HDMI 显示 Windows 锁屏与 Android 桌面。
- 中键的软件 evdev 注入已实板往返通过，未调用主机唤醒命令，切屏前后两台 guest 的 vCPU 身份相同。记录：`middle-to-windows.json`、`middle-to-android-verified.json`；图像为现有 VLC 的真实 HDMI 采集窗口，不是 guest 截图。
- **独立自启已在新 boot `0573300f-b483-474f-9906-4c223c74f04e` 验证。** 从启动至 HDMI 出图没有发送主机端驱动、guest、ADB 准备或显示启动命令。先记录真实 HDMI Windows 锁屏，再连接管理网络做只读查询。
- 五个服务均为 active/success，单元来自 `/usr/lib/systemd/system` 而非上一启动的 `/run` 链接；双 guest KVM enabled/running，Android boot_completed=1，两个母盘只读。见 `coldboot-01/readonly-boot-proof.json`。
- **实体中键往返验收通过。** 只读观察器记录了 Windows → Android → Windows，全程未注入输入、未发送切屏或唤醒命令；最终 QMP 确认双 guest 持续运行且 vCPU 身份不变。两侧真实 HDMI 图像已视觉复核，见 `coldboot-01/final-proof.json` 和 `coldboot-01/visual-review.json`。
- VLC 存在采集缓冲：第一次标记为 Windows 的即时截图实际仍显示上一帧 Android，原图保留但不作为 Windows 图像证据。有效回切图为 `coldboot-01/physical-middle-windows-settled.png`，Android 图为 `coldboot-01/physical-middle-android.png`。
- 当前 Windows 镜像未响应本轮 QMP ACPI 关机请求，部署前改用 Windows 电源菜单正常关机。服务停止先发正常关机请求，超时后 systemd 终止 QEMU；不能把该兜底称为 guest 干净关机。重要数据操作前应先在 guest 内正常关机。
- 首次独立启动尝试进入 `05c6:900e`，串口在关机后未记录到 `Linux version`，保留了 UEFI Non-Gunyah 和后续 SBL RamDump/boot_dload_entry 日志。用户长按 PWR 后恢复，在新 boot 完成独立自启验证；未刷写、未访问 NVMe。**固件偶发 900e 尚未修复，不能承诺每次上电或软重启均一次成功。**
- 宿主暖重启曾在 Linux 前进入 900e；本方案不修复该固件问题，验收采用正常关机后按 PWR 冷启动。
- 不增加网络功能、guest GPU 加速或 Windows 自动登录。
