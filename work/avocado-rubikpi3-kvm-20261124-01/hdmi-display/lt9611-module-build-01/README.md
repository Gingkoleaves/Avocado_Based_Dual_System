# LT9611 ARM64 模块：离线构建交付

**已生成补丁模块；仅通过主机构建、二进制对照、ABI 和行为检查，未在实板加载。** 本轮没有 SSH/ADB/串口、I²C 操作、驱动替换、复位、guest 生命周期操作或板端 NVMe 访问。

## 成品

- [补丁候选](artifacts/candidate/lontium-lt9611.ko)
- [候选独立调试文件](artifacts/candidate/lontium-lt9611.ko.debug)
- [原实板模块回退副本](artifacts/rollback/lontium-lt9611.ko)
- [未修改基线的重建模块](artifacts/baseline/lontium-lt9611.ko)
- [最小功能补丁](0001-lt9611-preserve-low-i2c-address.patch)
- `manifest.json` / `SHA256SUMS`：来源、验证状态和哈希清单。

| 项目 | 值 |
|---|---|
| 目标内核 | `6.18.52-03016-g143c1172c89b-dirty` |
| 格式 | ELF64，little-endian，AArch64，ET_REL |
| 模块名 | `lontium_lt9611` |
| 候选 Build ID | `12502f81ead3edac95860f0dc083f93b22e4c5f5` |
| 候选 SHA256 | `85d870c9d402f0e5d92c42be787d66f26974258eb91b79a509ca726b06fb608d` |
| 原实板模块 SHA256 | `2b1f5524eab27c90aeea8e93068707564c257c6352cf0c5ad8fdfd55a392e269` |
| vermagic | `6.18.52-03016-g143c1172c89b-dirty SMP preempt mod_unload aarch64` |
| 依赖 | `drm,drm_kms_helper,drm_display_helper` |

`rollback` 是上一轮从板上读取的原模块副本，不是重编译结果；`baseline` 才是本次重编译的未修改驱动。不要混用。

## 已解决的源码对应问题

上一轮补丁以 Linux stable v6.18.52 为参照，本次首次完整编译发现 Avocado 使用 `drm_atomic_commit` 和拆分后的 HDMI infoframe 回调，不能直接使用 stable 文件。

现已从固定元数据找到确切来源：

- [Qualcomm 元数据配方](https://github.com/avocado-linux/vendor-meta-qcom/blob/c8b75cf9af35a2e9dae5178d4430b7a48859db0b/recipes-kernel/linux/linux-qcom_6.18.bb)
- `SRCREV = 143c1172c89b56ba26b8c9fd7bdc63cb04bb79d0`，tag 注释为 `qcom-6.18.y-20261016`。
- [该提交的 LT9611 原源码](https://raw.githubusercontent.com/qualcomm-linux/kernel/143c1172c89b56ba26b8c9fd7bdc63cb04bb79d0/drivers/gpu/drm/bridge/lontium-lt9611.c)
- 原文件 SHA256：`5dedf7206de8ac9038c331467ed03e5d822057b1c033569031ae2b1153376a12`。

本次使用该文件构建基线，并应用原最小地址保护补丁；**没有手工改造 DRM 回调或关闭类型检查来绕过错误**。本交付的 Qualcomm 基线替代此前 stable 参照文件作为模块构建依据。

功能变化仍只有：对 `0x39` 设备跳过三项地址覆写，保留 `0x8024=0x76` 和后续掉电序列。依据 [2026-10-30 上游补丁及实板测试线程](https://lore-kernel.gnuweeb.org/dri-devel/20261030092527.131154-1-hongyang.zhao%40thundersoft.com/T/)。

## 验证结果

- 基线与原实板模块：**17 个运行时节及其重定位完全一致**。比较不包含构建 ID、`.modinfo` 原始布局、调试信息或 BTF；必需 `.modinfo` 字段另行逐项核验。
- 初次二进制对照仅有诊断文件名字符串不同；通过 `-fmacro-prefix-map` 恢复原构建的 `/usr/src/kernel/...` 路径后，运行时节比对全部一致。
- 候选：完整 Kbuild 编译、MODPOST 和链接通过，没有关闭编译错误或忽略未知符号。
- 候选与基线：模块名、vermagic、license、alias、depends 一致；47 个外部依赖符号集合一致，且全部存在于匹配 `Module.symvers`。
- 与原模块 DWARF 比较的结构尺寸一致：`module=1216`、`drm_bridge=352`、`drm_bridge_funcs=408`、`drm_atomic_commit=120`、`lt9611=760` 字节。
- 源码行为回归：精确 Qualcomm 基线的 2 项低地址测试预期失败，候选 **6/6 通过**；ASan/UBSan **6/6 通过**。
- 候选反汇编确认 `.text+0x8c0` 比较 `0x39`，相等时跳过三项地址设置；之后仍执行四项掉电写入。
- 分离调试信息后，交付 `.ko` 与未剥离构建结果的运行时内容完全一致。

这证明离线构建的一致性，**不替代内核加载或物理 HDMI 验证**。首次无图仍可能有独立的 DSI 输入链路问题。

## 构建材料与已处理问题

- 缓存 SDK 固定 digest：`d2afa0003b495a9ef5c1d324556ce6c0a44a5a5595ea564a2713ae4db30bbb46`。
- ARM64 编译器：`aarch64-avocado-linux-gcc 15.3.0`，与原模块编译器版本一致。
- 内核构建包：snapshot 221，`kernel-devsrc-6.18.52-03016-g143c1172c89b-dirty`；RPM SHA256：`7bf8b970eb937cc67f6de466939af2dd46935927e5a28043ac11976202506c3d`。
- 主机辅助程序使用本机 GCC 11.4.0；目标模块始终使用 GCC 15.3.0。编译容器禁网、无板端设备映射，共享 SDK 卷只读。
- 为补齐构建材料，本轮在主机下载了内核构建 RPM、ELF 分析工具包、固定元数据及确切驱动源文件；这里“离线”指脱离实板构建，不是声称所有依赖原先均已缓存。
- `modules_prepare` 曾按主机工具可用性重新生成配置及版本字符串，产生不适用的结果。已重新从原 RPM 恢复官方配置、生成头文件及偏移值，只保留辅助工具。最终构建前后 SHA256 核对均一致，栈保护偏移仍为 **1880**，未使用重新配置后的值。
- Ubuntu pyelftools 0.27 不能解析本构建的 DWARF，故仅用于 ELF 节/符号比较；结构尺寸从 GNU readelf 的 DWARF 输出读取。

## 当前限制

1. **没有 BTF**：匹配构建目录未提供 `vmlinux`，标准 Kbuild 输出 `Skipping BTF generation ... due to unavailability of vmlinux`。未伪造 BTF、关闭目标内核 BTF 配置或复制原模块的 BTF 到新代码。候选不提供模块 BTF 类型信息。
2. **外部模块身份**：候选没有原模块的 `intree=Y`；加载时会按 out-of-tree 模块处理，可能设置内核 taint 标记。
3. 匹配配置中 `CONFIG_MODULE_SIG`、`CONFIG_MODVERSIONS` 均未启用；候选未签名。此事实不代表未来其他内核配置也允许加载。
4. 实板状态本轮未重新读取，不能推断芯片已恢复到 `0x39`。不能直接热卸载当前桥、改写 `0x3b` 或自动重启。
5. 全部工作局限于主机工作目录，没有执行安装、depmod、modprobe、rmmod、unbind/bind 或重启。

## 复现与后续

完整构建现场保留在本目录的 `kernel-package/`、`build/` 和 `tools/`；交付归档只收录成品、源码、脚本与关键证据，不包含 1.2 GiB SDK 或完整展开的内核头文件。

在当前已准备的工作目录重新构建（不覆盖 `artifacts/` 成品）：

```bash
sh work/avocado-rubikpi3-kvm-20261124-01/hdmi-display/lt9611-module-build-01/tools/rebuild-existing.sh
```

脚本绑定本机现有 SDK 缓存卷；迁移机器需先恢复相同 digest 的 SDK、匹配构建包和原始生成文件，不能把仅相同版本号的另一内核树替代进来。

实板验证必须另行授权，并先落实 Avocado 只读系统/扩展层的部署与撤销方式、当前串口恢复入口以及受控复位条件。[回退原则](ROLLBACK.md) 已随包提供；恢复对象应为本包 `artifacts/rollback` 中的原模块，不能用重建 baseline 冒充原件。
