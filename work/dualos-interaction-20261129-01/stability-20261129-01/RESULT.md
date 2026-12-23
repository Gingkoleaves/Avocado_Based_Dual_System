# Android稳定性与双系统软件自启验收

## 结论

**Android侧修复已固化到 `20261129-native-03`。此前5次guest启动验证通过；随后又完成1次现场断电冷启动，两台KVM和原生HDMI自动启动，Android再通过300秒驻留检查。一次冷启成功不等于900e已根治或长期可靠性已经完全解决。**

当前HDMI为正常确认兼容提示后的Android桌面；中键或双击ScrollLock可切换Windows。最新现场证据见[真实冷启动报告](coldboot-01/RESULT.md)。

## 本轮修复

| 问题 | 修复及实际证据 |
|---|---|
| perfservice每约5秒崩溃 | 修正策略对旧minijail解析器残留errno的兼容性，使用等价数值常量；保留原权限语义和W+X限制。真实服务及多次启动中不再循环重启。 |
| 媒体服务共享内存被沙箱拒绝 | 修正真正使用的flattened media APEX策略，允许必要的memfd/ftruncate，并限制memfd flags。共享内存API通过，非法flags仍被拦截；最终5次启动无目标媒体服务崩溃记录。 |
| 旧libbinder不识别新内核通知 | 固定Android13专用内核将“已成功入队的冻结目标oneway通知”编码为旧完成通知。没有关闭freezer、修改队列或吞掉失败；模块签名强制校验和原信任证书保留。 |
| guest没有swap、后台浏览器被回收 | 补齐匹配的签名zram/zsmalloc模块，经既有Android启动阶段自动启用1GiB RAM压缩交换；不使用磁盘writeback，不增加guest物理内存配额。 |

新guest内核仍使用兼容模块ABI的release `6.6.52-rubik-android-owner04`，但构建版本为 **#4**，Image SHA256：
`8ca83d60d3b85623bf78a6bd03a717ef45388c469f690c29e36d0b215144b79a`。

## 启动与使用验证

| 检查 | 结果 |
|---|---|
| 整合候选完整启动3次 | 每次启动后180秒内system_server、SurfaceFlinger、netd、audioserver、mediaextractor、perfservice PID不变；当前启动日志无上述目标进程崩溃。 |
| 后两次Android启动确认时间 | 约48.7秒、61.0秒；guest boot ID确实变化，Windows及宿主显示PID保持不变。 |
| 持久化版本启动 | 正式单元无临时drop-in，独立工作盘及current内核启动，通过180秒观察。 |
| 完整双系统服务栈停/启 | Windows正常关机，无强杀；全部服务停稳后重新启动，两台KVM最终running。Android再通过180秒观察。宿主未复位。 |
| 原生图形与切屏 | 两路原生帧均1920×1080、非空；实际HDMI看到Android百度页与Windows桌面；中键、双击ScrollLock往返通过，切回Android无需额外点击捕获鼠标。 |
| 正常应用 | 设置启动成功；Firefox通过默认HTTPS入口正常显示百度，主进程及框架进程连续120秒未重启。 |
| 压缩交换实际工作 | 约76.45MiB换出页由约18.40MiB zram内存承载，证实不是只写了配置。 |
| 离线回归 | 启动包16项通过；Binder真实源码分支128项检查通过（原版4项预期失败）。独立libbinder解码和策略正/负对照另有记录。 |

完整服务停机测试曾过早检查PID：`systemctl stop target`返回不代表所有PartOf子服务已停完。日志证明服务正常结束，未强制终止；检查工具已改为等待明确的各服务停止任务，保留原失败及恢复记录。这不是Android崩溃。

## 不能混称已解决的事项

1. **900e与整板冷启**：随后已完成1次现场断电冷启动，最终自动到达双KVM和HDMI；早期串口因重枚举有缺口，不能排除固件内部重试。没有刷固件或修复900e根因，单次成功不能保证以后每次上电都成功。详见[本次冷启动报告](coldboot-01/RESULT.md)。
2. **VINTF兼容警告**：混合system/vendor仍报不兼容。未改指纹或跳过检查，仍可能需要在板端正常确认提示；不是完整Android BSP兼容/认证结论。
3. **Windows启动退出**：完整服务启动时，首个Windows QEMU约146秒后退出，退出码0，systemd重新拉起一次；随后进入登录界面，最终实际HDMI也看到桌面。未读取Windows内部事件日志确认原因，不把它称为“零重启稳定性通过”。本轮未改Windows内部配置。
4. **长期应用驻留**：有1GiB zram和短时间实际使用证据，但不保证Android永不回收后台应用。一次维护用MAIN/LAUNCHER Intent未解析，HTTPS入口成功；未据此声称所有应用入口兼容。
5. **Binder证据边界**：已实测旧库的解码缺陷并检查内核通知语义，但历史两次异常缺少同线程命令记录。专用真实freeze/thaw诊断被执行环境拦截，未运行；没有绕过该限制，也不宣称完成真实冻结队列的exactly-once验证。
6. **性能**：仍是原生2D软件渲染，不是GPU直通或3D硬件加速；本轮未测端到端输入到画面延迟。

## 持久配置与回退

- 当前release：`/var/lib/osyx/dualos/releases/20261129-native-03`
- Android工作盘：`/var/lib/osyx/guests/android/stable-working.qcow2`
- Android内核：`/var/lib/osyx/dualos/current/android-kernel/Image`
- Windows工作盘/vars保持原native路径，Windows单元字节未因本次稳定性修复改变。
- 发布包：[native-package-20261129-07.tar.gz](../native-package-20261129-07.tar.gz)，SHA256 `dbdba72e6f91070c9b413ff03d89a2d091794ead728ada965b3fd88c7b2088d6`。
- 回退目录：`/var/lib/osyx/dualos/backups/pre-android-stability-20261129-01/`，保留旧extension、原Android快照、整合前快照和推广收据；native-02 release及原native工作盘保留。
- 未访问板端NVMe，未覆盖母盘、修改宿主固件、热卸载LT9611或降低模块签名强制检查。没有导出构建私钥。

回退前必须正常停止Android并确认MainPID=0；不要在线改活动qcow2，不要并行启动旧测试盘。此次回退只需选择已有的独立工作盘和对应release，不应恢复旧全UFS镜像。

## 证据入口

- [机器可读汇总](result.json)、[三次启动记录](boot-cycles-01.json)、[完整服务启动](full-service-start-01.json)
- [最终图形/状态](stability-final-inspect-01/result.json)、[切屏](stability-final-hotkeys-01/result.json)、[切回自动捕获](stability-final-after-switch-01/result.json)
- [浏览器与zram观察](normal-use-observation.json)
- [Android实际HDMI](final-android-hdmi-01.png)、[Windows实际HDMI](final-windows-hdmi.png)
- [内核构建收据](kernel-candidate-02/receipt.json)、[Binder补丁](binder/0001-fixed-android13-pending-notification-compat.patch)
- [过程、失败候选及修正说明](PROGRESS.md)
