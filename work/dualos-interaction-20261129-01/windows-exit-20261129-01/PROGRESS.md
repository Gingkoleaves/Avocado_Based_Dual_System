# Windows 首轮退出只读调查（进行中）

## 实板冷启动记录与后续恢复

最新只读检查：用户后来报告重启成功。分辨率检查已确认新宿主boot ID `bac77b2f-2128-4b20-b686-04fa437e1678`、native-04、两台KVM active且重启计数0，SSH恢复。受控PWR恢复流程已按用户中断暂停，主线程未发起新的按键；当前只检查VLC/HDMI分辨率，Android警报暂不处理。见[分辨率检查](../resolution-check-20261130-01/RESULT.md)。

以下为首轮接电失败时的记录：

用户随后授权并报告完成断电重上电。本轮未获得Linux/双系统启动证据：UART在Power down之后记录4个SBL1片段，最后在PMIC初始化附近；HDMI无画面，指示灯持续亮，网口无载波、SSH不可达。用户确认供电条件未变。UVLO标记可能是锁存原因，不作持续欠压或电源故障定论；没有新启动证据可用于判断Windows回归。原固化及暖启动验证结果保留，见[本轮冷启动记录](../stability-20261129-01/coldboot-native04-01/RESULT.md)。

## 已确认

- 当前Windows PID3019，持续运行；Android PID2790、显示服务PID2780未改变。
- 本次冷启动：Windows首次进程于宿主单调时间35.53秒启动，182.20秒退出；systemd报告success，187.29秒重新启动。首次存活约146.7秒。
- 当前QEMU有 `-no-reboot`，没有 `-no-shutdown`、`-snapshot` 或显式 `-action`。因此guest内部reset也可以转换为QEMU退出，退出码0不能区分正常计划重启、错误恢复或其他原因。
- 本次宿主内核日志未找到OOM、Killed process、segfault或watchdog lockup匹配。QEMU只配置了-D，没有-d跟踪选项，debug日志为0字节。
- 当前块链是独立 `native-2d-working.qcow2` 到只读 `windows-base.raw`；没有临时snapshot层。
- 现有chardev仅QMP和parallel vc，没有guest agent或客体串口日志通道。
- 初始界面为Windows锁屏。已在视觉确认Bao Demo密码框后，通过原安装记录核验的凭据正常登录一次，未记录密码、未改账户，未自动重试。当前打开无用户Profile脚本的PowerShell读取System事件；没有更改启动项/电源设置，也未重启guest。

## 源码线索，尚未等同当前根因

原 `installed-provisioning-01/source/ShutdownTest.c` 是临时BaoHeartbeatShutdownTest程序。它等待十个新健康心跳记录，然后等待10秒，通过SeShutdownPrivilege和 `ExitWindowsEx(8,0x80040001)` 请求正常关机。

导入收据 `guest-transfer-01/state.json` 已核对：实际导入的是 `sealed-desktop/installed-windows.raw`，SHA256 `b7a70efd022ffb36a9bf4eb5757a3294eb992a2eeaa6973c7c65aaa5b443bef3`。该临时测试分支以此母盘为immutable_parent，方向为母盘→configure→nohid，不能倒推下游测试程序存在于母盘。未发现下游清理完成收据，但这不构成当前基盘含ShutdownTest的证据。后续工作overlay是否另加其他钩子尚未确认，不能据历史脚本直接删除任何项。

## 后续已取得的区分性证据

- 已先核对母盘来源，再正常登录读取System/Application事件。两次对应退出均有System 1001：`0x9F`、参数1=`3`，即设备栈电源IRP超时；不能再把宿主success当作Windows正常关机。
- `HiberbootEnabled=1`，Hibernate/Fast Startup可用，但尚未证明其与故障的因果关系，没有修改这些设置。
- 普通会话读取小转储被ACL拒绝后，用户明确批准正常UAC管理员只读采集。最新小转储802214字节，源与本机私有副本SHA256一致：`4bd42b996b4ad898dab239aa6455a6a31b6a07ffb8ba933d7b8ef16cb114696e`。
- 临时接收器、SSH反向转发和管理员采集窗口已关闭，令牌已删除；未修改ACL、驱动、启动项或电源设置，未主动重启guest。

## 尚未完成

函数级只读分析已完成并由主线程核对：匹配PDB将故障入口解析为VioGpuAdapter::VioGpuAdapterInit，GPU电源线程的分页读设备链为disk→viostor，Arg4到GPU FDO的指针链已闭合。系统处于Hibernate过渡，但小转储缺少磁盘CurrentState；尚不能证明磁盘已掉电、单一驱动责任或Fast Startup触发关系。分析程序已退出，无后台KD任务。

用户已明确授权并手动进入桌面。已在独立试验盘经正常UAC关闭休眠；三轮完整启动分别通过303.86、304.06、304.16秒观察，三次前置退出均为guest-shutdown。第三轮后复核Hibernate/Fast Startup仍不可用；基线2424仍保留，RecordID>2424的1001/41/6008/104查询成功且无匹配。用户随后授权固化。已发布native-04，正式Windows盘/vars与停止后的已验证试验来源SHA256一致，原盘、旧release、旧扩展及package-07回退包均保留。正式服务不含DropInPaths，multi-user开机依赖已核对；新Windows PID18854通过306.71秒、31次采样观察，无自动重启。Android、宿主及显示/焦点服务身份未变。此次有界验证与固化完成，但具体驱动根因、长期稳定及新版本实板断电启动未获证明。详情见[持久发布记录](promotion-20261129-01/README.md)。

当前结论与证据索引见 [FINDINGS.md](FINDINGS.md)；机器可读状态见 [findings.json](findings.json)。本文件前述PID是最近一次实板检查的观察值，不代表离线分析期间持续监控。
