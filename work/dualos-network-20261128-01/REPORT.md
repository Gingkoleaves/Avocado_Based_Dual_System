# 900e 与双 guest 网络调查

## 最新结论：联网已修复并验证

用户确认相同凭据可在其他设备连接后，进一步发现板端 OpenSSL 3.5.9 缺少 `legacy.so`。实际 wpa_supplicant 导入的 MD4/DES 运算无法加载其必需 provider，公开测试向量亦失败。以官方同版本源码构建并补入标准模块，主库及 OpenSSL 配置保持不变；随后真实 TJ-WIFI 认证约 1 秒成功。

Android 两个外部 HTTPS 站点均返回 200，TLS 验证结果为 0；Windows guest 使用明确的 HTTPS 协议且绕过代理访问 example.com，得到 200。双系统与显示服务继续运行，宿主和无线进程未为此重启。

详见 [算法依赖修复](PROVIDER-FIX.md)、[最终使用说明](README.md) 和 [最终状态](status.json)。以下保留分阶段调查记录；其中早期失败不代表修复后的当前状态。900e 仅完成故障窗口定位，仍未修复。

## 900e：已定位故障窗口，尚无已证实的安全修复

失败与成功的 UEFI 日志具有相同版本 `BOOT.MXF.1.0.c1-00364-KODIAKLA-1` 和非 Gunyah 配置 0x2。

- 失败：`Start EBS` → `Non-Gunyah based bootup` 后直接重入 SBL，没有 `Exit EBS`、`Linux version`。证据：`../avocado-rubikpi3-kvm-20261124-01/hdmi-display/autostart-20261128-01/coldboot-01/uart.raw` 第 627–635 行。
- 成功：同一句之后输出 `Exit EBS / UEFI End`，随后启动 Linux。同文件第 1085–1093 行。
- 后续恢复路径加载 RamDump 并枚举 05c6:900e。900e 不等于 9008，不能据此直接刷写。
- 不只暖重启会触发：普通 PWR 开机也出现过失败；长按 PWR 有成功恢复记录，但不是可靠性修复。RPMB Result=6 等错误在成功日志中也存在，不能据此烧录密钥或改 RPMB。
- 缺少的区分性证据是精确版本在 Non-Gunyah/EBS 回调间的代码路径与 fault PC/ESR/复位原因。当前不通过重复复位、刷写、JTAG、Secure Boot 改动或猜测性寄存器写入试错。

官方 PWR/供电说明：https://www.thundercomm.com/rubik-pi-3/en/docs/rubik-pi-3-user-manual/1.1.2/get-started/

公开相似案例不构成本机修复依据：https://community.rubikpi.ai/t/yocto-image-not-booting/228

## 网络初始证据

- 实板 boot ID：`0573300f-b483-474f-9906-4c223c74f04e`；调查期间保留宿主和 Android 运行。
- 宿主 wlan0 已连接开放的 `TJ-DORM-WIFI`，地址 `100.77.77.162/15`，默认网关 `100.77.255.254`。
- 宿主 HTTP GET 到 example.com 和 Microsoft 网络检测地址均被 302 重定向到校园 DrCOM 门户 `http://172.21.0.54/`。未提交凭据或绕过认证。
- Android eth0 已经通过 QEMU 用户态 NAT 获得 `10.0.2.15/24`；策略路由有经 10.0.2.2 的默认路由。不能仅因为 main 路由表没有 default 就添加重复路由。
- Android 记录 CAPTIVE_PORTAL；直接访问门户 IP 返回 HTTP 200。域名请求存在 DNS 超时，首选校园 DNS <dns-ip> 间歇性不响应，备用 <dns-ip> 更稳定；已临时调整首选顺序，没有修改 Wi-Fi 凭据。
- Windows 仍是 `-nic none`；PCI 根总线不支持热插入网卡，热插入试验失败后已删除临时 netdev。需要给该 guest 新增网卡并重启 guest，不需要重启实板。
- 已有 virtio-win 0.1.302 ISO 包含 NTARM64 NetKVM，catalog 中有 Microsoft Windows Hardware Compatibility Publisher 链。最终安装仍须通过 Windows 自身签名检查，不启用测试签名、不绕过认证。
- 宿主时钟为 1970，Android 为 2025；宿主 NTP 正尝试无可用 IPv6 路由的 Google 地址，探测国内 NTP 暂未收到响应。不得因此关闭 HTTPS 证书校验。

## 本轮修复与当前状态

- Windows 已正常安装 ARM64 NetKVM，Windows PnP Utility 报告 1 个驱动包成功加入，发布名 `oem2.inf`；没有绕过签名检查。
- 已加入独立用户态 NAT 和现代 VirtIO PCI 网卡，MAC `52:54:00:12:34:57`。仅 Windows guest 正常关机并重启一次，宿主 boot ID 不变，Android PID 2703 未变。
- Windows 当前 PID 9080，已观察到源地址 `10.0.2.15` 的 DNS 查询与 TCP/80 流量，见 `windows-nic-qmp-proof.json`。这证明虚拟网卡和 NAT 已工作，但不等于已验证通过校园认证后的完整外网业务。
- 持久版本已切换到板端 `/var/lib/osyx/dualos/releases/20261128-02`；原配置和 NVRAM 恢复点位于 `/var/lib/osyx/dualos/backups/pre-network-20261128`。安装用只读介质已在线移除，正常启动配置不再挂载它。
- 宿主及 Android 已按管理主机 UTC 做一次校时，见 `clock-repair.json`；未关闭 HTTPS 校验，NTP 自动同步仍未验证。
- Android 的 GET 请求已经能解析域名并获得校园门户 302 响应，宿主 Wi-Fi 的认证仍是外网访问阻塞点。

## 指南核对与认证尝试

用户提供的 `TJ-WIFI使用指南.docx` 已只读提取，原文件未修改。SHA256：`618096ec24599db1313ecb328b227694d0c952ed30865b242f81ce52b045a6b1`。摘录见 `tj-wifi-guide-extracted.txt`。

指南确认 WPA2 企业/AES、PEAP、MSCHAPV2；身份为统一身份认证用户名或 tj 开头的上网账号。Linux 示例勾选“不验证 CA”；正式证书配置可向学校获取 `TongjiCA.crt`，域名为 `tongji.edu.cn`。本次用户明确选择“仅本次连接”，因此不持久保存凭据。

- 旧串口输入流程在工具校验阶段退出，没有发送账号密码到认证服务器；改为加密 SSH stdin，先验证工具再提示输入。
- 第一次真正的 SSH 认证到达服务器证书阶段，60 秒内未完成，未收到明确密码拒绝，并恢复到原网络。记录：`host/tj-wifi-ssh-result.json`。
- v5 只把一次等待延长为 180 秒，并增加固定类别/阶段耗时，不修改认证算法、证书策略或密码，不循环重试。工具、脱敏单测和无凭据实板预检已通过。
- v5 已完成一次实际诊断：第 1 秒选中 PEAP、收到服务器证书并返回 `CERT_CHECK_SUCCESS`，第 61 秒报告 `EAP_FAILURE` 后立即停止，见 `host/tj-wifi-ssh-v5-result.json`。其中证书状态仍基于本次获准的不校验 CA 配置，不代表已经验证服务器身份。
- 这次不是输入等待超时或 180 秒预算耗尽；此前 60 秒预算恰好未捕获随后的失败事件。该通用 EAP 失败不能单独证明密码错误，也不能仅凭未出现内层方法分类就断言未进入内层认证。
- 失败后已只读确认恢复 `TJ-DORM-WIFI / COMPLETED / 100.77.77.162`，Windows PID 9080、Android PID 2703 与宿主 boot ID 均未改变。没有发起额外认证尝试。
- 修正了客户端失败收尾的重复副作用：板端已报告恢复旧网络后，客户端不再重复 remove/select 网络。新增回归先失败再通过，SSH 协议测试共 6 项通过。
- 核查了 wpa_supplicant 2.11 的公开相近问题：brcmfmac 报告涉及 PSK/SAE 的四次握手授权，另一 WPA-EAP 报告涉及 EAP-TLS/PKCS#11 ENGINE；没有据此把不匹配的补丁直接用于本次 PEAP。下一步需要区分同一凭据在其他设备新认证是否可用，再决定检查账号/设备策略还是板端兼容性。

相关排除依据：
- https://lists.infradead.org/pipermail/hostap/2024-August/042936.html
- https://bugzilla.redhat.com/show_bug.cgi?id=2303165

## 诊断工具修正

- Android `adb shell` 会重新解析命令。最初未引用 `--noproxy *` 导致通配符展开成根目录文件名，已改为 shlex.join 单条命令；该错误输出不作为网络诊断证据。
- ISO 使用硬链接；第一次仅解包 w11/ARM64 因缺少目标失败。第二次在新空目录同时解包目标和 w11 条目，原 ISO 未修改。
