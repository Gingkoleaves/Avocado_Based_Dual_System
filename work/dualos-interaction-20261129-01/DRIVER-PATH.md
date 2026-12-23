# 当前显示实现与原生驱动路径

## 当前状态（2026-11-29）

**Windows与Android均已通过驱动原生输出1920×1080，当前持久版本为 `20261129-native-03`。正常显示不依赖截图、录屏或VNC轮询。**

输入自动捕获和切屏已通过；Android新增Binder通知兼容、实际APEX媒体策略、性能服务策略和zram修复。此前5次guest启动验证后，又完成1次真实断电冷启动：双系统及HDMI自动启动，Android再通过300秒观察。早期UART有缺口、Windows首轮仍退出重拉一次，不能据单次成功宣称900e已根治。见[冷启动报告](stability-20261129-01/coldboot-01/RESULT.md)及[稳定性验收报告](stability-20261129-01/RESULT.md)。

```text
Android应用 / SurfaceFlinger（ANGLE / SwiftShader）
  -> 修复后的minigbm/gralloc
  -> HWC真实RGBA→XRGB像素转换
  -> guest virtio_gpu DRM/KMS scanout

Windows应用
  -> 签名ARM64 VirtIO GPU DOD驱动

两路guest
  -> QEMU原生SDL2 / Wayland后端
  -> 非root Sway pixman
  -> msm DRM/DPU -> LT9611 Port B -> HDMI 1920×1080@60Hz

USB键鼠
  -> libinput/Sway -> SDL -> USB HID / virtio-input
```

- 中键、双击ScrollLock在正式配置完成双向切换，两台KVM保持running。
- Python焦点辅助只发送虚拟HID唤醒，不获取或合成帧。
- ADB与QMP screendump用于维护/验收，不进入正常显示或普通输入通路。
- 采集卡/VLC只是管理PC上的观察工具；板端出图和guest自启不依赖PC执行启动命令。
- 完整服务栈重启及1次真实断电冷启动均已验证最终自动到达双系统运行状态；Windows首轮退出重拉现象仍在，偶发900e未根治。

## 清晰度与响应的准确范围

两guest均1920×1080。VLC已从1080p YUYV 5fps改为实际协商的MJPEG1080p30、100ms live cache。HDMI60Hz、采集30fps和guest实际渲染帧率是三个不同量。

原生输入6次诊断回传中位数24.56ms（7.70–60.08ms），包括ADB只读观察回传开销，不包含渲染、HDMI、采集和VLC显示；**端到端延迟尚未测量**。

当前仍用CPU软件渲染、HWC CPU转换、Sway pixman/llvmpipe，不宣称3D GPU加速、直通或零拷贝。

## 浏览器

官方Firefox161 ARM64已安装并设为HTTPS默认浏览器，正式盘实际HDMI显示百度正常网页。此前2GiB内存下明确出现LOW_MEMORY退出，现Android为2.5GiB。原WebView测试壳仍保留，不能把浏览HTTPS成功说成实现了缺失百度App的 `baiduboxapp://` 私有协议。

native-02阶段曾出现system_server Binder异常和Firefox后台LOW_MEMORY回收。native-03已修复可证实的通知协议/启动策略缺陷并启用zram，完成5次启动及120秒浏览器驻留验证；仍不能保证应用永不被后台回收。VINTF警告与900e根因仍未解决；一次真实冷启已验证自动启动成功，但有早期UART缺口和Windows一次退出重拉，详见冷启动报告。没有关闭签名检查、HTTPS证书校验或VINTF检查来隐藏问题。

## 仅供历史对照：已停止的演示链路

- Android：ADB screencap → Python合成 → fb0；旧输入用ADB命令。
- Windows：800×600 RAMFB → VNC取帧 → 同一Python前端。
- 宿主HDMI末端当时已使用修复的msm/LT9611驱动，但不代表guest已原生scanout。
- 当时前端约2fps；Android截图约467–709ms，ADB输入约61–75ms，VLC协商5fps。
- scrcpy/录屏优化分支已停止，未作为替代路线部署。

历史数值不是当前结果。旧软件、回退盘保留用于恢复，但不重新作为正式原生显示路径启用。
