# Rubik Pi 3 离线自启与本地切屏

## 已确定的目标

保存当前已验证实现；上电后由板端完成修复驱动加载、Windows/Android KVM guest 启动、Android 画面通道建立和 HDMI 显示，不依赖主机 SSH、ADB、VNC 客户端或联网。单击板端鼠标中键切换当前画面，原双击 Scroll Lock 继续可用。

默认显示 Windows；不增加 Windows 自动登录，不把演示密码部署到板端。Windows 开机可停在正常登录页，Android 独立完成启动。中键作为宿主切换键，不再传给 guest，左右键和滚轮保留。

## 实装方式

采用可撤销目录式系统扩展 `/var/lib/extensions/osyx-dualos`。其中 `/usr/lib/modprobe.d` 在 BSP 驱动同次合并时阻止原 LT9611 自动加载；systemd 的驱动 oneshot 校验固定内核、候选哈希和加载状态后显式加载已验证的 Port B 模块。原系统模块、UKI、设备树、固件不变，不热卸载桥。

应用、启动配方和修复模块保存在 `/var/lib/osyx/dualos/releases/20261128-01`，由 `current` 符号链接选定版本。系统扩展的 `/usr/lib/systemd/system/multi-user.target.wants` 启用 `osyx-dualos.target`；Avocado 的既有 ensure-extensions 服务会在合并后重新加载并启动 multi-user target。

两个独立前台 QEMU systemd 服务沿用已验证机器类型、磁盘、内存、KVM 和回环端口，不再 daemonize。Android 本地准备服务通过 guest 串口恢复 TCP ADB，等待 boot_completed=1；全部访问均在板端回环。HDMI 前端无需等待 Android 就可显示 Windows，Android 准备好后能够切换过去。

输入切换负责唤醒目标 guest，避免依赖主机 displayctl 的唤醒功能。切屏不暂停或重启 guest。服务停止时先请求 guest 正常关机，并设置有界等待；异常才由 systemd 终止 QEMU。

## 存档与回退

改造前实现已归档到 `archives/20261128-dualos-hdmi-verified`，压缩包 2137 个文件逐项验 SHA256。部署前正常关闭两台 guest，并用同一 /var Btrfs 文件系统的 reflink 保存 qcow2 和 Windows vars 离线恢复点；不访问 NVMe，不复制或改写母盘。

回退不卸载正在使用的显示桥：停止新服务，将新扩展移出发现目录并正常关机；下一次开机恢复原 BSP 行为。实现档案和旧前端路径保留。旧 /etc 合并视图是临时 overlay，不能把只在当前 /etc 中 enable 当成已持久化。

## 验证范围

主机 TDD 覆盖中键消费、重复事件、输入释放、唤醒、启动参数、模块匹配、串口就绪解析和本地服务依赖。板端先在当前已修复驱动启动中验证 systemd 服务，再做正常关机/按 PWR 冷启动验收；不使用已知不可靠的暖重启。

冷启动验收需确认无需主机命令：两个 QEMU running/KVM enabled，Android boot_completed=1，真实 HDMI 出图，并由板端实体鼠标中键往返切屏。没有完成冷启动或实体点击时必须标注未验证，不能用单测或软件注入冒充。
