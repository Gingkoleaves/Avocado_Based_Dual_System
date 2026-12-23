# Rubik Pi 3 双系统离线自启实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 板端上电自主启动双 KVM guest、HDMI 和鼠标中键切屏。
**Architecture:** /var 内版本化运行目录 + /usr 系统扩展黑名单及 systemd target；两个前台 QEMU 服务、本地 Android ADB 准备、独立显示服务。
**Tech Stack:** systemd 259、Python 3.13 私有运行时、QEMU 10.0.13、已验证 LT9611 Port B 模块。

## Global Constraints

- 原模块、UKI、固件、设备树、guest 母盘不改；不访问板端 NVMe、不热卸载 DRM 桥。
- 不增加 Windows 自动登录或部署密码。默认 Windows 正常登录界面；中键消费于宿主。
- 不依赖 SSH/主机/外网启动。仅回环开放 VNC/QMP/ADB。
- 暖重启已知不可靠，只做正常关机后的 PWR 冷启动验证。
- 不提交或推送；当前目录非 Git 仓库。

## Task 1：现状存档
- [x] 归档 app、goal、viewer-recovery、Port B 产物源码与补丁。
- [x] tar 流逐文件读取 SHA256，与源文件清单完全一致。
- [x] 请求 Windows ACPI 和 Android 正常关机，确认 QMP 关闭、QEMU 进程退出。
- [x] 在 /var 同一 Btrfs 上 FICLONE 两个 working.qcow2 和 vars.fd，记录路径、大小、哈希和恢复注意事项。

## Task 2：本地输入与唤醒
**Files:** hdmi-display/app/{display_core.py,display_backends.py,board_display.py,test_display.py}
**Consumes:** Linux EV_KEY BTN_MIDDLE=274，value=0/1/2。
**Produces:** 单次按下切换；释放和重复不传 guest；切换释放旧输入，选中目标自主唤醒。
- [x] 添加上述行为及断开设备后的恢复测试，先观察 RED。
- [x] 最小实现，保留左右键/滚轮与双 Scroll Lock；执行全部测试 GREEN。

## Task 3：启动包及测试
**Files:** hdmi-display/autostart-20261128-01/{boot.py,test_boot.py,build_package.py,recipe.json,driver.json}
**Interfaces:** verify_driver(kernel,module_path,sys_module,manifest)->bool；guest_arguments(args,name)->list；console_ready(bytes)->bool；boot.py driver|android-adb|stop-windows|stop-android。
- [x] 测试固定内核/模块 SHA/已加载 build ID 匹配与拒绝热替换，先 RED。
- [x] 测试前台参数去除 daemonize/pidfile、保留 KVM/磁盘/回环端口及独立日志，先 RED。
- [x] 测试串口真实提示符识别及输出标记不把命令回显当完成，先 RED。
- [x] 实现私有 Python 的驱动准备、板端 Android 串口/ADB 初始化和 guest 正常关机。
- [x] 构建下面的单元并测试依赖方向；不依赖 network-online.target。

```text
osyx-dualos.target
  osyx-dualos-driver.service (oneshot; 校验并 insmod)
  osyx-windows.service (Type=exec; 前台 QEMU; Requires/After=driver)
  osyx-android.service (Type=exec; 前台 QEMU; Requires/After=driver)
  osyx-android-adb.service (oneshot; After/Requires=android)
  osyx-display.service (Type=exec; After=driver/windows/android; 不等待 ADB)
```

## Task 4：部署和当前启动验收
- [x] 将完整包传入新 release 路径，逐文件校验；停止旧显示服务，保留旧 app。
- [x] 安装 /var/lib/extensions/osyx-dualos；只在当前 /run/systemd/system 链接同一单元做即时测试，不热刷新 /usr 挂载。
- [x] 启动 target；验证两 guest KVM、Android boot_completed、实际 HDMI 来源切换和输入事件。
- [x] 写明移出扩展/停服务/冷启动的回退步骤，不执行覆盖盘恢复。

## Task 5：独立冷启动验收
- [x] systemctl poweroff 正常关机，用户短按 PWR。
- [x] 无 SSH 启动命令情况下由串口观测服务自启；先验证画面，再恢复仅维护用临时 IP。
- [x] 物理 HDMI 和实体中键往返验收；未实测部分不能标为完成。

验证命令：
```bash
/usr/bin/python3 -I work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/app/test_display.py
```
```bash
python3 -I work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/autostart-20261128-01/test_boot.py
```
