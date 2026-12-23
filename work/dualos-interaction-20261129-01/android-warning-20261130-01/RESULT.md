# Android System 启动警报：只读诊断结果

> 本文保留初次只读诊断时点的结论。后续已完成原生启动检查重放、真实配套内核和镜像候选的离线验证；真机部署因直连 NO-CARRIER 尚未开始，详见[离线修复结果](offline-repair-20261130-01/RESULT.md)。下文“尚未制作候选”等表述仅指初次诊断阶段。

## 结论

用户看到的“There's an internal problem with your device. Contact your manufacturer for details.”来自Android框架的构建一致性检查。本次启动已明确记录 **VINTF返回不兼容（error=1）**，不是VLC分辨率问题，也不能据这句话认定主板损坏。

已经确认一个具体的配套冲突：**Android客体运行6.6.52内核，但当前FCM 7框架矩阵没有6.6内核条目，仅列出5.10.107与5.15.41两条内核族要求。** Android 13的匹配逻辑先比较内核主、次版本，再比较补丁版本；6.6不是因为数字更大就能匹配5.15。

这是当前软件声明与实际运行组合不一致的明确证据；**尚未取得同版本原生校验器的完整逐项失败报告，因此不声称这是唯一不匹配项，也不保证仅改一个版本字段就能解决。** 本轮没有修改guest配置、内核、指纹或警报逻辑，没有重启guest。

## 本次现场证据

- `sys.boot_completed=1`，Android 13 / SDK33，`ro.build.type=userdebug`，`ro.treble.enabled=true`。
- Android内核：`6.6.52-rubik-android-owner04 #4`。
- `/vendor/etc/vintf/manifest.xml`：`target-level="7"`，sepolicy声明33.0。
- `/system/etc/vintf/compatibility_matrix.7.xml`：kernel版本族为5.10.107、5.15.41，无6.6。
- 标准system/vendor/system_ext目录共只读采集34份VINTF XML；product/odm VINTF目录不存在，system_ext未另提供kernel兼容矩阵。

本次启动日志：

```text
01-09 10:50:01.876 393 393 E Build: Vendor interface is incompatible, error=1
01-09 10:50:01.876 393 393 E ActivityTaskManager: Build fingerprint is not consistent, warning user
```

日期按guest日志原样保留，不据此推定与宿主墙钟一致。

## 为什么会弹这句话

Android 13的调用链是：

`ActivityTaskManagerService.showSystemReadyErrorDialogsIfNeeded()` → `Build.isBuildConsistent()` → `VintfObject.verifyWithoutAvb()`。

在本机这种 **userdebug + Treble开启** 的情况下，Build走VINTF检查分支，返回非零就显示 `system_error_manufacturer` 对话框。外层虽然打印“Build fingerprint is not consistent”，但它是统一日志，不能直接等同于指纹字符串比较失败。

本机system fingerprint为QTI QSSI，vendor fingerprint为Radxa dragon_q6a，确实反映了移植组合；然而**不同来源的指纹本身不是这条Treble分支的直接比较条件**。只改成同一指纹、改build类型以跳过检查、伪装内核版本或屏蔽弹窗，都会掩盖问题，而不是完成配套验证。本轮没有采取这些做法。

`verifyWithoutAvb`是该框架原有的检查入口，并不是本轮关闭了AVB或驱动签名检查。

## 已排除的误判与限制

- FCM 7要求的audio、audio.effect、gatekeeper、graphics.mapper、health、power、thermal名称在采集到的vendor声明中均存在。HIDL枚举也能看到图形、音频等服务。这不等于所有HAL版本、实例、AIDL运行状态或完整VTS均已通过。
- 两个system_ext片段带前导C风格版权注释，Python严格XML解析器拒绝；但原生`lshal`能够加载框架VINTF注解，并识别相应框架服务。因此**不能把本地解析器报错直接认定为本次弹窗原因**，后续应沿用实际原生解析器核验。
- guest没有`checkvintf`命令；现有启动日志未提供完整native error字符串。`lshal`退出0只代表枚举成功，不代表完整VINTF兼容性通过。
- 已核对Android 13源码的mainline内核例外：它匹配`-mainline-`或`-mainline`后缀。本机内核名称不属于这个例外。
- 本轮检查前后宿主boot ID、Android/Windows/显示服务PID及重启计数不变；Android的system_server PID393、surfaceflinger PID200保持，boot_completed仍为1。

## 对当前使用的影响

该警报不阻止本次启动，但表示整套framework/vendor/kernel尚未满足其声明的兼容契约。此前运行与关键进程稳定性验证，不等于VINTF已经通过。可以暂时确认对话框后使用，但不应将警报视为纯装饰或宣称长期兼容性已解决。

不建议先恢复出厂、换硬件或改指纹。下一步应在保留当前正式盘与回退副本的前提下，先准备同版本的完整离线VINTF校验，再逐项区分“实现缺失”与“声明未适配”，形成与真实6.6内核功能、HAL和SELinux版本配套的修复候选；保留检查机制，不直接删条件让它通过。当前尚未制作或部署该候选。

## 证据索引

- [当前构建与启动日志](live-identity-and-logs.json)
- [具体检查结果](findings.json)、[检查结束状态](final-state.json)
- [设备manifest](live-vintf/vendor/etc/vintf/manifest.xml)
- [FCM 7框架矩阵](live-vintf/system/etc/vintf/compatibility_matrix.7.xml)
- [全部标准路径VINTF摘要](live-vintf-summary.json)
- [原生HAL枚举与日志检索](native-manifest-consumers.json)

## 对照源码

- [AOSP Android 13 Build.isBuildConsistent](https://android.googlesource.com/platform/frameworks/base/+/refs/tags/android-13.0.0_r1/core/java/android/os/Build.java)
- [警报调用处，本地副本第5689行](upstream-android13-r1/task-manager/ActivityTaskManagerService.java:5689)
- [警报原文资源，第5323行](upstream-android13-r1/strings.xml:5323)
- [JNI VINTF入口，第96行](upstream-android13-r1/vintf-jni/android_os_VintfObject.cpp:96)
- [内核主/次版本匹配规则，第67–80行](upstream-libvintf-android13/KernelInfo/KernelInfo.cpp:67)
- [RuntimeInfo检查，第79–105行](upstream-libvintf-android13/RuntimeInfo/RuntimeInfo.cpp:79)
