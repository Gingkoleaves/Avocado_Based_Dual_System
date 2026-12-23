# Android 启动稳定性推进记录 — 2026-11-29

## 目标与当前状态

用户要求继续解决Android稳定性，稳定开机到达双系统运行状态。已完成5次有界guest启动验证及随后1次真实断电冷启动功能验收；这些通过样本不是全部兼容性或长期可靠性保证。最新现场结论见 `coldboot-01/RESULT.md`。

- 当前已推广：`/var/lib/osyx/dualos/current -> releases/20261129-native-03`；native-02完整保留作为回退。
- Android正式工作盘为 `/var/lib/osyx/guests/android/stable-working.qcow2`；kernel来自current/android-kernel/Image。整合候选3次完整启动、正式版本1次启动均通过各180秒关键进程/当前启动崩溃日志检查，zram自动启用。
- 完整双系统服务栈停/启及最终图形、输入、普通应用观察已完成。初次验证脚本过早检查PartOf子服务，正常停机并未失败；等待全部子服务停稳后完成启动，保存了原检查失败和恢复记录。该服务测试阶段未复位宿主；随后已完成1次现场断电冷启动，自动启动通过，早期UART因设备重枚举存在记录缺口。
- 完整栈启动期间Windows首个进程约146秒退出，systemd拉起后进入登录界面，最终HDMI看到桌面；内部原因未确认。不能把完整栈最终可用解释为Windows没有任何启动重启。
- 原Android母盘和 `/var/lib/osyx/guests/android/native-2d-working.qcow2` 未改写。
- 回退目录：`/var/lib/osyx/dualos/backups/pre-android-stability-20261129-01/`，含 `android-before.qcow2`、策略v1整合前快照、各阶段收据。
- v1独立工作盘：`/var/lib/osyx/guests/android/stability-working-v1.qcow2`。已修正system_ext性能服务策略和旧system媒体策略副本；运行内核仍为原版#3。
- 整合v2保留为离线验证源盘：`/var/lib/osyx/guests/android/stability-working-v2.qcow2`，包含真正APEX媒体策略、zram自动加载、兼容内核#4；正式盘通过正常停机后的FICLONE取得。
- 试验 `/run/systemd/system/osyx-android.service.d/90-stability-trial.conf` 已移除。正式Android单元来自 `/usr/lib/systemd/system`，恢复既定 `Restart=always`。

## 已定位与实测

### 性能服务循环重启

原 `/system_ext/bin/perfservice` 每约5秒因minijail策略解析失败SIGABRT。错误不是缺文件，也不是重复mremap本身：删除重复项仍失败。

已用当前平台libminijail实测：符号常量AF_UNIX/PROT_EXEC会保留预设errno=EINVAL，数值常量会清除errno；原解析器在正常EOF仍检查残留EINVAL，错误报告getmultiline失败。源码和当前ELF对应路径已核对。

候选使用等价的Linux arm64数值常量（AF_UNIX=1、PROT_EXEC=4、PROT_WRITE=2），并移除重复的mremap定义；没有放松W^X或AF_UNIX规则。真实perfservice在私有mount namespace内存活到5秒诊断截止；全局原文件当时未改变。v1启动后perfservice242在120秒观察内不再重启。

### 媒体共享内存策略

当前Linux6.6没有ashmem设备，libcutils走memfd。原策略不允许memfd_create，真实共享内存API在独立受限进程中失败；增加受限的 `memfd_create: arg1 in 3` 与 `ftruncate: 1` 后API成功。非法memfd flags仍被拦截，性能策略的W+X仍被拦截。

重要纠正：v1修正的 `/system/etc/seccomp_policy/mediaextractor.policy` 不是实际服务优先读取的副本。启动日志仍有7次media.extractor崩溃；二进制字符串明确实际路径为 `/apex/com.android.media/etc/seccomp_policy/mediaextractor.policy`。这是flattened APEX，实际文件位于system分区 `/system/apex/com.android.media/etc/seccomp_policy/mediaextractor.policy`。`media-apex-01/` 已对正确副本完成离线补丁、标签保持、fsck和全分区摘要。

`policy-services-01` 的120秒PID观察通过，仅说明开始观察后的稳定窗口，不能抵消早期启动崩溃。`observe_stability.py` 已收紧为同时拒绝本次启动中媒体/性能服务崩溃记录。

### Binder协议兼容

准确平台libbinder SHA `445255f9609d6298fe582e0fed11186127e43af76164c63e29c9d42c98ec37ef`，与原QTI框架库逐字节一致。原内核Image SHA `ba2be5636602434d7e070a0ca870f9d2f139693d8f419ebe62ecc31fa25948de`。

当前库不认识Linux6.6的 `BR_TRANSACTION_PENDING_FROZEN (0x7214)`。独立进程的真实libbinder解码实测：complete=0、pending=0x80000000、frozen=0x80000002、dead=-32、unknown=0x80000000；各项只注入本进程的一次返回，没有发送真实事务或操作现有服务。

内核单行兼容补丁只将已成功排队的pending完成通知编码为旧 `BR_TRANSACTION_COMPLETE`，保留事务队列、冻结状态、错误和spam处理。真实源码分支测试128项通过，原版4项预期失败。它针对固定旧用户空间，不是通用上游ABI方案；将来升级用户空间要重评估。

`kernel-candidate-02/receipt.json`：
- 新Image SHA `8ca83d60d3b85623bf78a6bd03a717ef45388c469f690c29e36d0b215144b79a`。
- release仍`6.6.52-rubik-android-owner04`以保持模块ABI；新build version为#4，时间`Sun Nov 29 05:02:01 UTC 2026`。
- 原配置SHA `e9f296bd4c9fa4d9f110161035f8c62938019cf14ae79706224c0c07e5d5501e`、模块签名强制检查、原签名证书、内建导出CRC均保持。
- 签名证书SHA `9e03edb4553def875aded65e28fe7a5a58b29a6c7ec91e5a70ad79a5ddfc1d05`。首次私有构建因Kbuild重生密钥被检查拒绝，未部署；补齐原x509.genkey与命令依赖后重建，通过原密钥/证书一致性检查。
- 没有导出私钥。私有构建目录在已授权Linux文件系统 `<ANDROID_USERSPACE_ROOT>/stability-kernel-private-20261129-01/`（0700）；主数据盘不支持Linux AUX文件名，因此未在该盘构建完整内核。

专用真实freeze/thaw诊断子任务被执行环境拦截，未执行，也没有绕过。历史两次framework异常缺少同线程实际0x7214记录，不能声称完成事件级归因或已实测真实冻结后exactly-once；后续以源码语义检查与常规启动/驻留试验明确界定证据。

### 压缩内存

原guest无swap；内核已配置ZRAM=m、ZSMALLOC=m，vendor已有swapon_all/fstab.zram，但模块目录指向未提供的vendor_dlkm，因此模块未加载。

新模块保留原签名信任链，已在原#3内核通过强制签名加载并实测1GiB zram启用，不使用磁盘writeback、不额外增加guest物理内存。试验中的shell printf曾逐段写sysfs导致4KiB配置，已在确认无活动swap后用单次写入修正；持久方案使用Android原生fs_mgr，不依赖该诊断程序。

`zram-vendor-01/` 保留全部原生图形库，新增签名模块 `/vendor/lib/osyx-modules/`、`on fs`加载入口，并将既有fstab.zram配置从256MiB改为1GiB。无SELinux策略或lmkd关闭操作。

宿主modinfo会把同名zsmalloc的宿主builtin信息代入外部文件，故验证须使用 `modinfo -k 6.6.52-rubik-android-owner04` 并直接读ELF .modinfo；原模块并非坏包。

## 验证与整合待办

1. 已完成整合盘全system/vendor前后SHA、qcow2检查、标签保持；原生图形库未被替换。
2. `integrated-boot-01/02/03` 均通过，至少180秒关键PID不变、没有目标服务的本次启动崩溃，swap约1GiB；后两次从启动命令到可确认就绪约48.7秒、61.0秒。`boot-cycles-01.json`记录guest boot ID确实变化、宿主boot ID和Windows/显示PID不变。
3. 持久包 `native-package-20261129-07.tar.gz` SHA256 `dbdba72e6f91070c9b413ff03d89a2d091794ead728ada965b3fd88c7b2088d6`；唯一改变的既有systemd单元为Android，原Windows/宿主显示配方保持。启动包16项回归通过，新增内核/工作盘测试先红后绿。包不含私钥。
4. `production-boot-01`正式启动和`full-service-boot-01`完整服务启动均通过180秒观察，总计更新后5次Android启动成功。两路原生1080p、实际HDMI、切屏和自动捕获已复验，设置与默认HTTPS浏览器启动成功，浏览器/框架进程再保持120秒。zram实际承载约76.45MiB页、使用18.40MiB内存；最终结论见 `RESULT.md`。
5. 当前仍出现系统/vendor VINTF不兼容警告（Build日志error=1），未改指纹或跳过检查；checkvintf命令在此guest不存在，不假称已取得详细匹配报告。
6. 已完成1次现场断电冷启动，双KVM/原生HDMI自动恢复，Android再通过300秒观察；早期UART重枚举导致缺口。900e故障窗口仍是早于Linux/guest的UEFI EBS，根因未修复；不将一次功能通过当成长期可靠性保证，也不靠猜测刷固件或JTAG试错。

## 操作注意

- SSH使用现有ssh-direct config并覆盖端口22及HostKeyAlias；不要读取私钥。
- 板端Python/ADB仍为hdmi-runtime，native子进程须清除LD_LIBRARY_PATH。
- qemu-img dd的count是包含skip的输入上限；读取分区用count=(offset+size)/bs。首次短读被长度检查拒绝，任何补丁写入前即停止；修正后v1前后完整分区SHA均通过。
- 不访问板端NVMe，不热卸载LT9611，不改变Secure Boot或模块签名强制检查，不覆盖原guest母盘，不协调其他CCD会话。
