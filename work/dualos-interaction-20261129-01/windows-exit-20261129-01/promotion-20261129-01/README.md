# Windows 禁用休眠方案：native-04 已固化并验证

**后续冷启动更新：**随后一次接电验收未通过，最后UART输出在SBL/PMIC阶段。用户之后报告重启成功；分辨率只读检查已确认新的宿主boot ID `bac77b2f-2128-4b20-b686-04fa437e1678`、native-04及两台KVM运行，SSH已恢复。恢复过程未连续记录，因此不改写首轮结果。本页的推广PID仍是历史快照，详见[冷启动记录](../../stability-20261129-01/coldboot-native04-01/RESULT.md)和[当前分辨率检查](../../resolution-check-20261130-01/RESULT.md)。

## 结论

用户授权的持久发布已完成。板端正式配置现指向 `20261129-native-04`，Windows使用独立正式盘与vars，不再依赖试验用 `/run` 覆盖或管理电脑操作。沿用Avocado现有开机依赖，不新增并行启动机制。

正式服务启动到1920×1080锁屏后，**连续306.71秒、31次采样通过**：Windows PID18854未更换，自动重启计数0，无DropInPaths，两台guest始终KVM enabled、running。

Android PID2758、Sway PID2748、seatd PID2742、焦点服务PID2760及宿主boot ID均未变。Android只读复核boot_completed=1，六个核心/服务PID集合与试验结束时相同。没有强杀guest、重启宿主、回刷UFS、访问NVMe或热卸载显示驱动。

**边界：**本轮验证持久配置、正式服务启动和有界驻留；没有进行新的实板断电冷启动。禁用休眠是已验证的规避方案，不是具体驱动根因或900e已根治的证明。正式副本继承的是已完成三轮启动及System事件核对的试验盘；本轮没有再登录正式副本重复读取guest日志。

## 正式路径与校验

- Release：`/var/lib/osyx/dualos/releases/20261129-native-04`
- Current：`/var/lib/osyx/dualos/current -> releases/20261129-native-04`
- 工作盘：`/var/lib/osyx/guests/windows/stable-working.qcow2`
- Vars：`/var/lib/osyx/guests/windows/stable-vars.fd`
- 服务：`/usr/lib/systemd/system/osyx-windows.service`，Restart=always，DropInPaths为空。
- 包：`native-package-20261129-08.tar.gz`（12403627字节）
- 包SHA256：`cf2f9ad739966919782e6def1e95c148a2a8918569685567041de05ddabd58ae`

安装前通过正常ACPI system_powerdown关机，90.16秒后捕获guest-shutdown事件。离线Btrfs FICLONE后，源与正式副本的启动前哈希一致：

| 文件 | 字节数 | 源/目标相同的SHA256 |
|---|---:|---|
| stable-working.qcow2 | 30769283072 | `c41685c8fe9c814b4aca0869cdc3425fe136b81b6988bf58f26844007f90a0fe` |
| stable-vars.fd | 67108864 | `3f79a1c0e282b09a8c3a5326ee0d131d4c548785ed5a61e3fde6128d6f69cb6c` |

这是**首次正式启动前**的哈希，不是运行中可写文件的恒定哈希。源与正式qcow2检查均无错误，backing仍为既有只读母盘。实际QEMU argv与原配置逐项比较，仅工作盘和vars路径不同。

与package-07相比，新包内容仅改变Windows服务和recipe中的两条路径；Android内核、签名模块、SDL模块、显示、输入、热键及所有其他文件/symlink完全一致。17项配置/显示/热键测试、5项推广守卫测试通过。

## 开机机制

正式扩展位于 `/var/lib/extensions/osyx-dualos`。`/usr/lib/systemd/system/multi-user.target.wants/osyx-dualos.target` 指向 `../osyx-dualos.target`，systemd解析出的multi-user Wants包含该target。

本BSP的标准systemd-sysext.service被mask、target的UnitFileState显示disabled；真正加载流程由Avocado extension/ensure-extensions服务负责。本次保持该机制，未unmask、未另加启动脚本。试验用 `/run/systemd/system/osyx-windows.service.d/97-hibernate-trial.conf` 已移除。

## 回退材料

板端目录：`/var/lib/osyx/dualos/backups/pre-windows-stability-20261129-01/`：
- `extension-before/`：上一正式扩展。
- `promotion.json`：原/新release、磁盘路径、停止时哈希、保留PID及安装阶段。
- `trial-dropin-before.conf`：安装前试验配置，仅用于恢复原试验现场，不是长期生产配置。

以下均已确认保留：
- native-03 release及原 `native-2d-working.qcow2` / `native-2d-vars.fd`。
- 已验证试验盘及试验前回退副本。
- 板端 `/var/lib/osyx/dualos/staging/native-package-07.tar.gz`，SHA256 `dbdba72e6f91070c9b413ff03d89a2d091794ead728ada965b3fd88c7b2088d6`。

回退需先正常关闭Windows、核对退出原因并确认文件无占用，再保存当前扩展，恢复旧扩展/current链接，移除本任务覆盖，刷新扩展及systemd后启动所选旧盘。恢复上一正式盘与恢复禁用休眠试验盘是不同选择；不得在运行中覆盖镜像或切换vars，不需要回刷整块UFS。

## 证据

- [包收据](package.json)、[安装收据](state.json)
- [正常ACPI关机](shutdown.json)
- [源盘检查](source-qcow2-check.txt)、[正式盘检查](production-qcow2-check.txt)、[backing链](production-backing-chain.json)
- [实际运行配置](installed-runtime-check.json)
- [306.71秒观察](production-observation.json)、[最终状态](final-state.json)
- [正式锁屏画面](../hibernate-trial-01/production-end.png)
- [此前三轮试验及日志核对](../hibernate-trial-01/README.md)
