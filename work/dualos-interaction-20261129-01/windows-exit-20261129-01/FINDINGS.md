# Windows首轮退出：已确认的只读诊断结果

## 已确认的故障机制

**这两次首轮退出对应Windows蓝屏重启，不是单纯的正常计划关机。**

Windows System日志事件1001记录：

| Windows显示时间 | 对应场景 | BugCheck | 参数1 |
|---|---|---|---|
| 2026-11-29 07:32:35 | 本次真实冷启动后的首次退出 | `0x9F` | `3` |
| 2026-11-29 06:08:34 | 完整服务栈启动后的首次退出 | `0x9F` | `3` |

同一时段还有Kernel-Power事件41，说明前一次系统未正常结束。时间与宿主记录相差8小时显示偏移，对应关系与进程退出/重新启动时间吻合。

微软将 `0x9F / 参数1=3` 定义为 **DRIVER_POWER_STATE_FAILURE：某个设备对象长期阻塞电源IRP**。参数2是设备栈PDO，参数3是TRIAGE_9F_POWER，参数4是被阻塞IRP。

QEMU的 `-no-reboot` 会把guest的重启请求转成QEMU退出，systemd再按 `Restart=always` 拉起。因此宿主看到“success/退出码0”不能证明Windows内部正常；这次内部事件已经提供了蓝屏证据。

证据：[System事件画面](system-exit-events-settled.png)、[WER应用事件](application-wer-events.png)、[机器可读记录](findings.json)。

## 已核对但不能误用的线索

- 宿主本次内核日志没有OOM、Killed process、segfault或watchdog lockup匹配。
- 实际导入源为 `sealed-desktop/installed-windows.raw`，SHA256 `b7a70efd022ffb36a9bf4eb5757a3294eb992a2eeaa6973c7c65aaa5b443bef3`。
- 发现的 `BaoHeartbeatShutdownTest.exe` 属于该母盘之后的下游测试分支，不能因它存在就断言当前基盘有定时关机钩子；没有据此删除任何启动项。
- `powercfg /a`显示Hibernate/Fast Startup可用，注册表 `HiberbootEnabled=1`。这只是候选条件，尚未建立与本次IRP超时的因果关系；Kernel-Boot 27查询没有匹配记录。
- 早期WER应用日志故障桶为空，未直接给出驱动名。后续离线转储证据已收窄到GPU电源处理与disk→viostor分页读链；尚未确立单一驱动责任，没有网卡故障证据。

## 小转储与分析状态

最近小转储：`C:\Windows\Minidump\112926-19125-01.dmp`，802214字节。

普通会话读取被Windows ACL拒绝后，用户明确授权本次管理员只读采集。通过正常UAC完成复制，没有改ACL或安全设置；Windows源文件与本机副本SHA256一致：

`4bd42b996b4ad898dab239aa6455a6a31b6a07ffb8ba933d7b8ef16cb114696e`

副本仅存用户本机的私有目录，文件0600、目录0700；没有上传第三方。临时回环接收端和SSH转发已关闭，一次性令牌已删除，管理员采集窗口已退出。[复制收据](dump-copy-receipt.json)

### 离线解析已成功：GPU电源请求阻塞于分页读取

先前KD超时已定位为Wine可选NatVis初始化兼容问题；在任务私有工具目录可逆移走Visualizers后，调试器成功进入命令提示符。加载精确匹配的微软公开映像/PDB，启用 `SYMOPT_EXACT_SYMBOLS`，最终证据脚本退出0。转储实际内核为 **10.0.26100.9457 ARM64**，没有按WER外层报告的build26300猜选符号。

[原始KD证据](analysis-tools/local-cdb-prep-20261129/logs/dump-diagnostic-01/kd-final-evidence.log)已经主线程逐项核对：

- BugCheck四个参数与Windows事件完全相同。
- Arg2 PDO由 `pci` 管理，附加FDO驱动为 `VioGpuDod`；实例为 `PCI\VEN_1AF4&DEV_1050&SUBSYS_11001AF4&REV_01\3&11583659&0&10`，即VirtIO GPU。
- Arg4当前栈位置是该GPU FDO，`IRP_MJ_POWER / IRP_MN_SET_POWER`，目标设备状态D0，`PendingReturned=1`，`ShutdownType=PowerActionSleep`。
- `!poaction` 显示 `Action=Sleep / System State=Hibernate`，并将同一IRP明确关联到电源工作线程。
- 该线程执行到 `viogpudo+0x17e80` 时进入硬缺页处理，随后经 `IoPageReadEx → NTFS`，停在 `NtfsWaitOnIo / KeWaitForSingleObject`。
- `!analyze -v` 的故障桶为 `0x9F_3_POWER_DOWN_disk_IMAGE_viostor.sys`。这是存储掉电路径的自动归类，不能单凭它判定 `viostor` 独自有错。

**当前可确认GPU电源请求、分页读等待和Hibernate过渡三者相连；具体驱动实现责任及最初触发条件尚未最终确认。** 此结果不单独证明Fast Startup是触发原因，也不是网卡故障证据。KD记录的系统uptime为1:23:33.586，与本次QEMU存活约147秒不同；暂不把两者当作同一计时基准或自行解释成已证实的恢复启动。

`!irp`、`!devstack` 扩展在Wine中仍会异常退出（`0xc0000409`，退出9）；没有将这两条命令冒充成功。上述对象与IRP字段通过匹配内核PDB的官方类型命令取得，后续补充分析没有反复重试已知失败的扩展。

### 函数级补充已完成

本地GPU/存储驱动均为 `100.103.104.30200`。PE标识与转储一致，两份配套PDB在精确符号模式下成功加载为 `private pdb symbols`。主线程已核对三份补充日志：

- **具体入口：**`viogpudo+0x17e80` 精确对应 `VioGpuAdapter::VioGpuAdapterInit`。完整调用链为 `PopIrpWorker → dxgkrnl设备电源处理 → VioGpuDodSetPowerState → VioGpuDod::SetPowerState → VioGpuAdapter::SetPowerState → VioGpuAdapterInit → 缺页处理 → NTFS等待`。
- **IRP关联闭合：**直接读取Arg4的 `Tail.Overlay.CurrentStackLocation` 得到 `ffffa50ca7be6bb8`，其DeviceObject确为GPU FDO，而非仅根据固定地址猜测。
- **存储链闭合：**该线程的分页读IRP为 `ffffa50caa0b4560`，当前位置 `IRP_MJ_READ` 对应 `\Driver\disk`，其下层设备驱动为 `\Driver\viostor`。
- **电源状态缺口：**disk电源扩展的 `CurrentState` 所在内存不在小转储内，下层viostor设备的Dope为NULL。因此不能证明磁盘当时在D3、已掉电或为何I/O未完成。
- **分页属性边界：**GPU入口位于PAGE节；保存的PC指向入口，ESR异常类别为指令中止，支持代码取指异常。但保存的FaultAddress与PC不同，精确缺页地址尚未解释。FDO含 `DO_POWER_PAGABLE`，PDO不含，Trap显示PreviousIrql=0；微软允许合规的PASSIVE_LEVEL分页电源处理，不能单凭PAGE节或这组标志就宣判驱动违规。
- **黑盒记录：**Last boot succeeded=TRUE，Last boot shutdown=FALSE，Last boot id=18，System sleep transitions to on=1，Sleep Checkpoint=16。两个位置的Sleep in progress字段含义未解释；uptime与宿主进程时长的差异仍未解决，不能据此单独证明Fast Startup。

补充证据：[函数、IRP、标志与黑盒](analysis-tools/local-cdb-prep-20261129/logs/supplement-02/kd-fault-flags-blackbox.log)、[分页读设备链](analysis-tools/local-cdb-prep-20261129/logs/supplement-02/kd-paging-storage-links.log)、[viostor下层与缺失电源状态](analysis-tools/local-cdb-prep-20261129/logs/supplement-02/kd-storage-power-state.log)。分析程序已退出，不再有后台KD分析任务。

## 后续受控验证与固化（已完成）

没有凭自动故障桶更换GPU或存储驱动。此次有界验证针对“避免休眠相关启动路径是否消除首轮超时”：在正常停机并保留Windows工作盘和独立vars回退副本后，仅在试验副本关闭Windows休眠（依赖休眠的快速启动也不可用），保持驱动、QEMU资源参数不变，完成3次Windows完整关机/启动检查。

通过条件：每轮进入登录界面后至少观察300秒，Windows QEMU不因该故障退出重拉，检查没有新的对应0x9F事件。Android及宿主保持运行，不进行实板断电，也不强制杀死未正常退出的guest。若失败则保留新证据并回退，不叠加换驱动等其他变量；即使通过，也只能证明该规避路径在这些样本中有效，不能直接认定单一驱动根因或900e已修复。

这一步会修改Windows电源设置并中断Windows使用。用户随后明确选择“执行对照试验”，在回退副本和镜像检查通过后手动正常登录。已在独立试验盘关闭休眠；三轮完整启动分别通过303.86、304.06、304.16秒观察，前置退出均为guest-shutdown。第三轮后复核Hibernate/Fast Startup仍不可用；System基线2424仍存在，RecordID>2424的1001/41/6008/104查询返回0且无匹配。此次有界试验验收通过，未证明驱动根因已修复。当前已进一步固化为native-04，正式盘和vars独立保留，试验用运行时覆盖已移除。正式服务再通过306.71秒观察，无异常重启，Android/宿主及显示服务未停；回退材料完整保留，见[持久发布记录](promotion-20261129-01/README.md)。本轮未重新进行实板断电验收，亦不宣称驱动根因已修复。关闭休眠会移除休眠保存能力，无法保留已有休眠会话；回退以停机备份为准，不只假定重新启用设置能恢复原会话。参考：[微软休眠开关说明](https://learn.microsoft.com/en-us/troubleshoot/windows-client/setup-upgrade-and-drivers/disable-and-re-enable-hibernation)、[电源管理设备标志](https://learn.microsoft.com/en-us/windows-hardware/drivers/kernel/setting-device-object-flags-for-power-management)。

## 只读诊断阶段的操作边界（不含上述后续授权试验）

- 正常登录原演示账户一次，凭据与原安装记录核验，未记录密码、未改账户、无自动重试。
- 经用户明确授权使用一次正常UAC管理员采集；没有改guest文件权限。
- 只读查询System/Application事件、电源支持与配置元数据；没有更改驱动、启动项、快速启动、休眠或电源设置。
- 没有重启或关停Windows、Android或宿主，没有读取SAM、访问板端NVMe、启用内核调试或绕过签名。
- 新增/修改仅为本机诊断工具、私有分析环境和证据记录；目标Windows未安装新调试软件。

参考：[Microsoft：Bug Check 0x9F](https://learn.microsoft.com/en-us/windows-hardware/drivers/debugger/bug-check-0x9f--driver-power-state-failure)。
