# 双系统 TJ-WIFI 联网：已修复并实测

## 结果

- 宿主已成功认证 **TJ-WIFI**，取得 `100.81.9.70`；修复后的认证约 1 秒完成。
- **Android**：`https://example.com/`、`https://www.baidu.com/` 均返回 HTTP 200，`tls_verify=0`，未跳过 HTTPS 证书校验。证据：[android-internet-proof.json](android-internet-proof.json)。
- **Windows**：在 guest 内使用系统 curl、显式 HTTPS 默认协议且绕过代理访问 example.com，返回 HTTP 200。证据：[windows-https-verified.png](windows-https-verified.png)，该图是 guest VNC 控制台检查，不冒充 HDMI 采集图。
- 两个 guest 通过各自虚拟以太网/NAT 共享宿主 Wi-Fi，系统内显示“以太网”是正常的，不需要分别扫描 SSID。

## 修复内容

1. **Windows 原本没有网卡。** 已通过正常 PnP 安装 ARM64 NetKVM（`oem2.inf`），加入现代 VirtIO PCI 网卡和独立用户态 NAT，MAC `52:54:00:12:34:57`。配置已持久保存，安装介质已在线移除且不再长期挂载。
2. **板端 OpenSSL 缺少 legacy provider。** 实板 wpa_supplicant 调用的 MD4/DES 接口因此不可用，阻断 PEAP/MSCHAPv2 所需的密码计算。补入匹配 OpenSSL 3.5.9 的官方标准模块后，公开测试向量由失败变为通过，随后真实 EAP 认证成功。详见 [PROVIDER-FIX.md](PROVIDER-FIX.md)。
3. 宿主及 Android 做过一次校时；接入 TJ-WIFI 后宿主 NTP 恢复。没有关闭 HTTPS 校验，没有降低 TLS 安全等级。

## 凭据范围

遵循用户选择的 **“仅本次连接”**：校园账号密码只交给板端运行中的认证进程，未写入聊天、日志或持久 Wi-Fi 配置。**重启后需要重新认证。** 网卡配置和算法模块本身会保留。

本次仍使用明确获准的实验性 PEAP/MSCHAPv2、不校验服务器 CA 的设置。正式证书配置可按学校指南取得 `TongjiCA.crt` 并校验 `tongji.edu.cn`，本次没有擅自更改这个约定。

## 部署与回退

- 双系统运行版本：`/var/lib/osyx/dualos/releases/20261128-02`，由 `current` 链接选定。
- Windows 持久单元：`/var/lib/extensions/osyx-dualos/usr/lib/systemd/system/osyx-windows.service`。
- 网络配置回退材料：`/var/lib/osyx/dualos/backups/pre-network-20261128`，含旧单元、清单、current 目标及新增网卡前的 NVRAM 副本。必须先正常关闭 Windows，不能在运行中覆盖 vars 或工作盘；配置回退不自动回滚 guest 数据。
- Crypto 持久扩展：`/var/lib/extensions/osyx-wifi-crypto`；仅新增 `legacy.so` 与版本元数据。**没有替换 libcrypto/libssl，也不要把构建目录中新生成的主库拿去覆盖系统主库。** 模块匹配 OpenSSL 3.5.9，系统升级后应重新核对。
- Crypto 回退应在维护停机/无线进程退出后进行：移出该扩展并处理当前运行层新增模块，不进行运行中强制卸载。
- 本次没有为 crypto 修复重启宿主或 guest；此前仅为加入 Windows 网卡正常重启过一次 Windows。网络/provider 持久文件已部署，但没有为了再次冷启动验收而冒险触发 900e。
- 原母盘、板端 NVMe、固件及驱动签名策略未改。

## 900e 仍未修复

已定位失败窗口在 UEFI 的 EBS/OS 交接附近，但缺少 fault PC/ESR 或精确固件回调证据，不能宣称根治。普通 PWR 开机也曾失败；长按 PWR 只是有成功记录的恢复办法。本轮没有为调查额外复位或刷写实板。

[完整调查记录](REPORT.md) · [指南摘录](tj-wifi-guide-extracted.txt) · [最终状态](status.json)
