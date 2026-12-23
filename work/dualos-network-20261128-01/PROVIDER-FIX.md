# PEAP/MSCHAPv2：已证实的 OpenSSL 运行时缺件

## 证据

- 实板 `wpa_supplicant v2.11` 动态导入 `EVP_md4`、`EVP_des_ecb`、`OSSL_PROVIDER_try_load`；可执行文件 SHA256：`c65a8115103372b5d5f1dc431ba66119073eb8ba3aa6ed621a97f785b1303fe0`。
- 上游 2.11 的 `crypto_openssl.c` 中，`md4_vector()` 与 `des_encrypt()` 会调用 `openssl_load_legacy_provider()`，该函数尝试 `OSSL_PROVIDER_try_load(NULL, "legacy", 1)`。失败时指针仍为 NULL，下次调用会再尝试。
- 实板 OpenSSL 为 **3.5.9，2026-09-29**，默认 MODULESDIR 为 `/usr/lib/ossl-modules`；该处没有 `legacy.so`，进程也未加载此模块。
- 从同一官方包源取得的 3.5.9 主库与实板逐字节匹配：
  - libcrypto.so.3：`ec35c0d38a69350fe8a62e88de86062d4259924f1e15101b22b2062e05ffa452`
  - libssl.so.3：`75dac8db46a7605be3079163a8cd3221c18940e9269446d75e0deecc6934c0d6`
- 使用匹配的原生 OpenSSL 命令测试时，加载 legacy 明确返回 ENOENT。公开的 MSCHAPv2 NT-hash/MD4 与 DES-ECB 测试向量均失败，见 `provider-before.json`；这些测试没有使用任何用户凭据。
- 已检查的官方目标包文件索引中没有 legacy.so，因此不能只靠安装一个已找到的模块包补齐。

## 修复方式

从官方 OpenSSL **3.5.9** 源码构建标准 legacy provider，仅部署 `legacy.so`，不替换板端 libcrypto/libssl，不自行实现密码算法，不修改 TLS 版本或安全等级，不更改 PEAP/MSCHAPv2 参数。

源码 SHA256：`603f5602e2eef00d77fbd429d34dcd5822bb301757a1bc9cdb24c670f1eb859a`，已与官方发布的 SHA256 核对。构建在无网络、无板端设备映射的容器中进行；共享 SDK 只读，目标 C 库/头文件解包到独立 sysroot，主机 Perl 标准模块也只读挂载。

构建脚本：`tools/build_legacy_provider.sh`。
验证脚本：`tools/probe_provider_algorithms.py`。

## 修复验证

- 候选模块已构建：SHA256 `5f860bc4f80128d0d39ad084c88ae5aa5764814e27d5afbf4a831e59392e40bd`；Build ID `40bda384b2fe12bc6ae2de3e569cca6ed5a8539f`。
- 隔离候选路径下，公开 NT-hash/MD4 与 DES-ECB 向量均通过，见 `provider-candidate.json`。
- 已补入当前 `/usr/lib/ossl-modules/legacy.so`，默认路径下两项再次通过，见 `provider-installed.json`。两个主库与 `/etc/ssl/openssl.cnf` 的 SHA256 保持不变。
- 持久扩展为 `/var/lib/extensions/osyx-wifi-crypto`，只含该模块与扩展版本元数据；未重启宿主、guest 或 wpa_supplicant，未修改密码、TLS 等级或证书策略。
- 真实 TJ-WIFI 认证已验证：补齐模块后约 1 秒内出现 `EAP_COMPLETION_SUCCESS`、`EAP_SUCCESS`、`CONNECTED`，宿主取得 `100.81.9.70`。现有 wpa_supplicant PID 2667 已实际映射该模块，无需重启进程。见 `host/tj-wifi-after-provider-result.json`。
- Android 在两个外部站点得到 HTTPS 200 且 `tls_verify=0`；Windows guest 控制台对 example.com 得到 HTTPS 200，未使用 insecure 选项。见 `android-internet-proof.json` 与 `windows-https-verified.png`。
- 凭据仍按用户要求仅用于本次连接，未保存；新模块与网卡配置会保留，但重启后需要重新认证。900e 固件问题未因本次网络修复而解决。

回退：没有进行运行中卸载。需要回退时移出上述扩展，并在维护停机时处理当前运行层的该文件；不要替换 libcrypto/libssl。此模块按 OpenSSL 3.5.9 构建，系统升级后需要重新核对兼容性。未为本次修复再次整板冷启动，以避免已知 900e 问题。

## 来源

- https://w1.fi/releases/wpa_supplicant-2.11.tar.gz
- https://github.com/openssl/openssl/releases/download/openssl-3.5.9/openssl-3.5.9.tar.gz
- https://repo.avocadolinux.org/2026/edge/target/rubikpi3/repodata/repomd.xml
