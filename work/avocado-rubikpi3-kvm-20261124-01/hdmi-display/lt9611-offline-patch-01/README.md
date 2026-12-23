# LT9611 低地址休眠保护：离线补丁候选

**状态：源码补丁与主机行为回归已验证；未构建可加载的新内核模块，未接触实板。**

本目录只处理 `0x39` 设备休眠期间的地址覆写，不修复所有 HDMI 无图问题。当前候选不具备实板部署资格。

## 内容

- [0001-lt9611-preserve-low-i2c-address.patch](0001-lt9611-preserve-low-i2c-address.patch)：标准 unified diff。
- [baseline 源码](baseline/drivers/gpu/drm/bridge/lontium-lt9611.c)：Linux **v6.18.52 参照文件**，不是声称已恢复的 Avocado dirty 源码树。
- [candidate 源码](candidate/drivers/gpu/drm/bridge/lontium-lt9611.c)：上述基线应用补丁后的完整驱动文件。
- [主机行为测试](host-tests/test_sleep_sequence.py)：直接提取并编译候选真实 C 函数，不复制一份 Python 算法冒充驱动测试。
- [回退说明](ROLLBACK.md)：源码反向应用及未来实板部署的回退条件。
- `rollback/lontium-lt9611.ko`：上一轮从板上取证的原模块副本；**不是新构建的修复模块**。
- `manifest.json`、`SHA256SUMS`：来源、边界与文件完整性清单。

## 唯一功能变化

`lt9611_sleep_setup()` 将原八项写入分为公共设置、地址引脚设置和掉电设置：

- 保留公共 `0x8024=0x76`。
- 对 `client->addr == 0x39`，跳过 `0x8023=0x01`、`0x8157=0x03`、`0x8149=0x0b`。
- 保留 `0x8102=0x48`、`0x8123=0x80`、`0x8130=0`、`0x8011=0x0a`。
- 对 `0x3b`，保留原寄存器顺序和值。

除一个地址常量及该函数外，文件逐字节不变。没有修改 GPIO reset、DSI 时序、PLL、设备树、GPU 固件、唤醒函数或日志措辞，也没有顺带改变原有错误处理策略。

功能逻辑依据 Marek Szyprowski 的 [2026-10-30 上游补丁及 RUBIK Pi 3 验证线程](https://lore-kernel.gnuweeb.org/dri-devel/20261030092527.131154-1-hongyang.zhao%40thundersoft.com/T/) 移植到 v6.18.52 基线；不包含该提交额外的错误日志措辞修改，不声称这是上游提交的原样补丁或已合入版本。原源码许可证及版权头保持不变。

## 来源绑定与限制

| 材料 | 核验值 |
|---|---|
| 参照源码 SHA256 | `045233e1221d1069d710aae17e91677a0c50af4fecc556820672ad4035002a8d` |
| 上轮实板内核 | `6.18.52-03016-g143c1172c89b-dirty` |
| 原实板模块 SHA256 | `2b1f5524eab27c90aeea8e93068707564c257c6352cf0c5ad8fdfd55a392e269` |
| 原模块 / live / 匹配 debug Build ID | `5c9d14d0742ed8abfc4443aaea07286db19b5c23` |
| 匹配 debug CRC32 | `356226e6` |
| 原模块编译器 | GNU C11 15.3.0 |

参照文件来自 `gregkh/linux` 的 `v6.18.52`；休眠、唤醒行为及调试行号已经与原模块对照。但完整 Avocado dirty 树与补丁集尚未取回，不能把参照文件等同于整套构建输入。

本次只使用主机已有文件、原生编译器和离线工具；没有 SSH、ADB、串口、I²C、模式切换、刷写、复位或 guest 生命周期操作，也没有新下载软件包。

## 离线验证

| 检查 | 结果 |
|---|---|
| 未修改基线 | 6 项中 2 项预期失败，均为 `0x39` 地址覆写；其余 4 项通过 |
| 补丁候选 | 6/6 通过 |
| ASan + UBSan | 6/6 通过，无检测报告 |
| 反转地址判断的错误变体 | 测试成功检出 |
| 把保留的 `0x8024=0x76` 改错的变体 | 测试成功检出 |
| 应用→撤销→重新应用 | 无 fuzz、无 offset，文件字节分别与基线/候选一致 |
| `git apply --check` / 反向检查 | 均通过，无需 Git 仓库或提交 |

测试替换的是硬件边界 `regmap_multi_reg_write`：记录真实 C 函数发出的寄存器序列，并检查休眠标志和重复休眠/唤醒行为。**没有模拟芯片内部机制、I²C 失败、真实内核结构布局或 DRM 调用时序**；这些不能由主机单元测试证明。

初次测试框架因 `-Wextra` 对 Linux 常用的省略零初始化字段发出警告而编译失败；已调整测试编译选项，保留日志 `logs/harness-initial-compile-error.log`。该失败不计入上表的红测；有效红测来自之后实际运行的两个断言失败。

在项目根目录复现候选测试：

```bash
python3 -I work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/lt9611-offline-patch-01/host-tests/test_sleep_sequence.py work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/lt9611-offline-patch-01/candidate/drivers/gpu/drm/bridge/lontium-lt9611.c
```

```bash
python3 -I work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/lt9611-offline-patch-01/host-tests/test_sleep_sequence.py work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/lt9611-offline-patch-01/candidate/drivers/gpu/drm/bridge/lontium-lt9611.c --sanitize
```

若将路径换为 `baseline/...`，预期退出码为 1、两项断言失败。日志见 `logs/baseline-red.log`、`logs/candidate-green.log`、`logs/candidate-sanitizers.log`、`logs/patch-integrity.json`。

## 构建与下板门槛

本次没有生成新 `.ko`，不声称通过完整内核编译、modpost、ABI、签名或加载验证。后续完整模块构建应使用匹配的内核构建头文件、`.config`、生成头文件、符号版本材料及 GCC 15.3.0 工具链，并先核对未修改基线与实板模块的差异，不能仅凭 `vermagic` 相同认为兼容。

下板必须另行明确授权与部署/回退机制。Avocado 的系统目录可能只读，不能预设直接覆盖 `/lib/modules`；当前不提供自动安装、卸载或重启脚本。

补丁只能防止下一次休眠改址，不会自动把已经失联的桥恢复到 `0x39`。首次 HDMI 无图仍有独立证据缺口；不能把上述单元测试作为物理 HDMI 出图证明。
