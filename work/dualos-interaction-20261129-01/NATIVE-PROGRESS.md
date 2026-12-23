# 原生显示迁移进度（2026-11-29）

## 当前结论

两台 KVM guest 均通过驱动原生输出 **1920×1080**，正常画面不经过ADB截图、VNC轮询或录屏。Android稳定性修复已固化到 **native-03**；此前5次guest启动验证通过，随后又完成[1次真实断电冷启动](stability-20261129-01/coldboot-01/RESULT.md)，两台guest与HDMI自动启动、Android再稳定观察300秒。900e根因、Windows首轮退出及完整system/vendor兼容性仍未完全闭环。

- 当前：`/var/lib/osyx/dualos/current -> releases/20261129-native-03`。
- 发布输入：`native-display/package-20261129-07/`、`native-package-20261129-07.tar.gz`。
- Android正式盘：`/var/lib/osyx/guests/android/stable-working.qcow2`；guest内核为current/android-kernel/Image（build #4），自动启用1GiB zram。
- [最新稳定性验收报告](stability-20261129-01/RESULT.md)、[机器可读结果](stability-20261129-01/result.json)、[最新原生图形和状态](stability-20261129-01/stability-final-inspect-01/result.json)。
- [实际Android HDMI](stability-20261129-01/final-android-hdmi-01.png)与[实际Windows HDMI](stability-20261129-01/final-windows-hdmi.png)已查看；中键、双击ScrollLock与无需点击捕获均复验通过。
- 正式target和服务从 `/usr/lib/systemd/system` 加载，临时试验覆盖已移除。此前完整服务测试没有复位宿主；随后已正常关机并由现场断电、重新上电，冷启动后的服务仍自动加载，未手动启动guest。
- **边界**：VINTF警告仍在；Windows完整启动中出现一次退出后由systemd拉起，内部原因未确认；900e尚未修复，不能把软件栈重启当成整板上电可靠性证明。

以下保留native-01/02图形迁移记录。涉及PID、浏览器内存样本和整镜像SHA的描述属于当时状态；图形三库与原生输入链仍沿用，最新稳定性状态以上方报告为准。

## 正常显示与输入路径

```text
Android SurfaceFlinger / ANGLE / SwiftShader
  -> minigbm/gralloc -> HWC真实RGBA→XRGB转换
  -> guest virtio_gpu DRM/KMS
Windows -> 签名ARM64 VirtIO GPU DOD
  -> QEMU SDL2 / Wayland
  -> 非root Sway pixman -> msm DRM/DPU -> LT9611 Port B -> HDMI

USB键鼠 -> libinput/Sway -> SDL -> guest USB HID / virtio-input
```

Python仅保留启动维护和workspace焦点唤醒；ADB、QMP screendump和VLC窗口图仅用于维护/取证，不是正常显示数据通路。Windows回环VNC维护端口保留，没有轮询前端。旧 `osyx-display.service`、`osyx-hdmi-goal.service` 均inactive。

## 输入验收与尚未完成项

- [native-02正式热键测试](sdl-focus-production-hotkeys-01/result.json)：真实USB设备evdev测试注入，中键2→1→2、双击ScrollLock2→1→2均通过；两 guest 前后均running、KVM enabled。这是自动测试，不是新的人类手动验收反馈。
- Android已由触控板语义的VirtIO Tablet改为相对VirtIO Mouse；Windows保留USB Tablet。
- [首次无需点击测试](sdl-focus-production-auto-01/result.json)、[切屏后无需点击测试](sdl-focus-production-auto-after-switch-01/result.json)：只注入REL_X=17，guest收到对应00000011，未出现BTN事件。实板记录还直接显示：Android在隐藏workspace尚未grab，切到workspace2后自动进入grab，无需额外点击。
- [移动、滚轮与按住拖动事件](sdl-focus-production-mouse-01/result.json)通过，没有先发捕获点击。证明输入事件链，不等于每个应用的拖拽语义均已验证。
- 原生USB键盘Enter、普通字符、退格及Ctrl/W组合的DOWN/UP已在guest观察到。诊断工具最初选到不声明Ctrl/Alt的键盘副接口，已按capabilities改选完整主接口并复验；未把该注入错误当成驱动故障。Firefox关标签快捷键的应用效果未确认。关闭兼容性提示使用正常输入；未改指纹或关闭VINTF检查。
- **原自动捕获失败已修复**：原SDL初始化无INPUT_FOCUS会返回，后续仅对absolute鼠标重试。现在仅在全屏FOCUS_GAINED增加重试，窗口模式与ENTER规则不变。精确Debian源码、真实ABI对照、红绿测试与隔离模块部署见 [SDL修复记录](native-sdl-build/SDL-FOCUS-FIX.md)。
- 中键、双击ScrollLock及[Ctrl+Alt+ScrollLock](sdl-focus-ctrl-alt-scrolllock.json)三种切换入口均完成往返测试；组合键测试后Android无未释放按键、MetaState=0。

## 浏览器、清晰度与延迟

- 官方Firefox161 ARM64已安装在正式Android盘，HTTPS默认解析到 `org.mozilla.firefox/org.mozilla.fenix.IntentReceiverActivity`。
- Android内存2560MiB，Windows3072MiB；低内存回收尚未消除。[最新退出记录](sdl-focus-retry-firefox-exit-info.txt)显示Firefox主进程2233于guest时间03:40:31在importance=400的后台状态被LOW_MEMORY回收，之后重新启动为15600；不能宣称主进程持续存活或低内存问题已修复。
- [native-02真实HDMI百度画面](sdl-focus-final-baidu-hdmi.png)已取得；打开页面前后system_server413、SurfaceFlinger200未变。旧WebView测试壳保留。此结论是正常HTTPS浏览，不是实现缺失百度App的 `baiduboxapp://` 协议。
- 原设置关闭可选技术/交互数据发送，自动崩溃报告关闭；本次崩溃询问已取消，未选择发送。
- 正式复验首次打开浏览器期间，`system_server` 在 `scheduleEnterAnimationComplete` 的Binder调用发生 `RuntimeException: Unknown error`，PID379→4491；SurfaceFlinger仍195，guest没有重启。DropBox还保留2026-11-28另一处Binder回调同类异常。准确底层原因未证实，不通过关闭安全机制或盲改freezer掩盖。恢复后Firefox重新打开百度；不能据此声称Android全系统长期稳定。
- 恢复后的[120秒有界观察](production-browser-stability-01.json)通过：system_server4491、SurfaceFlinger195、Firefox6242未变，scanout持续enabled。这不抵消前述异常，也不是长期稳定性保证。
- 宿主HDMI：1920×1080@60Hz。VLC/采集卡：实际协商MJPEG1920×1080@30fps，live cache100ms。30fps不是实测guest渲染帧率。
- 6次诊断输入回传：7.70、19.17、24.24、24.88、25.61、60.08ms；中位数24.56ms。计时从宿主evdev写入至guest getevent经ADB返回，**包含诊断回传开销，不含显示阶段，不是端到端输入到画面延迟**；测试前显式捕获过鼠标。
- VLC离屏窗口图不用于延迟测量；取证前须确认窗口内容已刷新。不能将旧pixmap内容误判为guest当前画面。

## 已部署驱动产物

| 组件 | SHA256 |
|---|---|
| gralloc primary02 | `08909107a1e13969c9dc796649ce2120910584444d19a4e3c2fb90b248e81e5c` |
| HWC冻结final | `7647f0a1509e99491e9a07f91d46397174a703a35031211a0ad63743bcc1edcb` |
| Mesa RW＋LINEAR插件 | `4e748b62f93aa61c5a70c5e2d4bb2ac5ff51433091b8e145f98d65a22057b256` |
| 最终vendor build04 | `9cca97fa44261b719e3922554d4cd9d9b529e0a08b844ecb4b8a66682faf9d8a` |
| Android专用SDL焦点修复模块 | `65d9f6ec53d1f30398f0945abb0038dcbe84b47f32a805b1216ca979a85c7cc8` |

- gralloc：GPU-only按需导入、拒绝protected/NULL映射；仅无3D virtio_gpu使用配对primary并释放master。GETPARAM输出按真实Linux6.6 ABI使用int32。映射12项、节点选择15项测试通过。
- HWC：真实RGBA→XRGB CPU转换，48项源码测试通过；不是只重标FourCC。等待acquire fence、DMA_BUF_SYNC、blocking atomic；slot复用重新分配存储以避免覆盖host仍在读取的缓冲区。
- 严格导出集合不完全等同原库，原下游精确revision未证实；force-mode属性为空。不能声称完整ABI等价或Android认证通过。
- Windows：官方viogpudo100.103.104.30200，catalog/时间戳校验、正常Windows PnP安装（oem4.inf）；未关闭签名验证。没有有效Win32_VideoController版本查询截图，不冒称有。
- 原生启动/焦点/双击ScrollLock/隔离模块目录回归15/15通过；SDL真实源码函数测试21/21通过（未修复源码有3项预期失败）。

## 历史失败候选（不可作为当前部署输入）

- Mesa01–04未完成Android UI scanout；色条仅是底层阳性对照。
- BGRA协商／opaque XR view候选在当前SkiaGL不能创建可渲染SkSurface，SurfaceFlinger SIGABRT，不能推广。
- A18预发布HWC有NULL client target重绑几何问题，只写入离线v2盘，未启动；已由冻结final取代。
- 初期primary候选把GETPARAM写入宽度错当64位；primary02才是修复后的部署版本。
- 未关闭RescueParty来压住框架崩溃，也未恢复scrcpy/录屏分支。

## 工作盘、回退与边界

活动工作盘：
- `/var/lib/osyx/guests/windows/native-2d-working.qcow2`
- `/var/lib/osyx/guests/windows/native-2d-vars.fd`
- `/var/lib/osyx/guests/android/native-2d-working.qcow2`

QMP运行时block graph确认两个base.raw与Windows AAVMF_CODE均只读，只有独立工作盘/vars可写。推广前两guest已正常关机；离线FICLONE和qemu-img check成功，未对推广后的大盘伪称做过完整SHA比较。

回退资料：
- `/var/lib/osyx/dualos/backups/pre-sdl-focus-20261129-01/`：SDL修复前Android离线快照、native-01扩展、trial/promotion收据；原SDL模块和native-01 release均保留。仅回退SDL时应正常停Android，恢复旧扩展/current后reload/start，无需还原guest磁盘或停止Windows/HDMI服务。不要直接运行最初针对旧截图扩展的推广脚本。
- `/var/lib/osyx/dualos/backups/pre-native-20261129-01/`：promotion.json、旧配置、旧extension、失败BGRA盘。
- `/var/lib/osyx/dualos/trials/native-graphics-20261129-01/`：原before回退盘及推广前Windows trial盘/vars。
- Android `native-2d-working-v3.qcow2`：推广前验证源盘；当前不得和canonical盘混用或并行启动。
- [推广日志](native-promotion.log)、[初始Android回退收据](android-backup-receipt.json)、[初始Windows回退收据](windows-backup-receipt.json)。

恢复镜像前必须显式停止对应guest并确认MainPID=0，离线创建新的工作副本，不覆盖活动盘或母盘。Windows正常关机预算300秒，单元330秒；不能因短时无退出事件而强杀。旧扩展包含截图演示链，不应作为常规“原生修复”重新启用。

本任务未访问NVMe、刷新固件、热卸载LT9611或使用JTAG。900e仍未修复。显示仍为软件渲染的原生2D链路，不是3D加速、GPU直通或零拷贝。校园网凭据仍仅本次连接，整板重启后需重新认证；这不改变本地双guest自启配置。
