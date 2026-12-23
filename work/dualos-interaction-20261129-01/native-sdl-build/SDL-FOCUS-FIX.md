# SDL 全屏相对鼠标自动捕获修复

## 根因与改动

原 QEMU SDL 初始化只尝试一次 `sdl_grab_start()`，尚未获得 `SDL_WINDOW_INPUT_FOCUS` 时会返回。后续 `FOCUS_GAINED` / `ENTER` 仅为绝对鼠标自动抓取。因此 Android 的相对 VirtIO Mouse 在全屏首次启动后可能必须点击一次。

[补丁](artifacts/fullscreen-focus-grab.patch)仅增加4行：在 `FOCUS_GAINED` 且全屏、尚未grab时重试原 `sdl_grab_start()`。原函数继续检查图形控制台和SDL输入焦点；窗口模式不变，单纯ENTER不会重抓相对鼠标。没有模拟点击、ADB input、取帧或视频转码兜底。

## 产物和兼容性

- Debian源码版本：`1:10.0.13+ds-0+deb13u1`；精确源码经签名索引核验。
- [交付模块](artifacts/ui-sdl.so)：67568字节；SHA256 `65d9f6ec53d1f30398f0945abb0038dcbe84b47f32a805b1216ca979a85c7cc8`。
- 原configure及qemu-stamp.py正常生成 `qemu_stamp_a9371758a1e437061506b0809ed62421f673a439`；没有手改stamp、生成header或二进制指令。
- 原Debian调试文件以debuglink CRC、Build ID和supplementary Build ID核验；基线/修复产物的96个结构或联合体、21个枚举与原模块一致，导入导出、符号版本和动态依赖无差异。
- 323个生成header除trace的#line源码路径外相同。strip前后可加载节一致，无RPATH/RUNPATH。
- [验证收据](artifacts/verification.json)、[ABI对照](artifacts/abi-audit.json)、[构建/测试日志](logs/final-verification.log)。

## 验证

- 实际源码函数测试：未修复21项中3项失败；修复后21/21通过。主线程独立复跑相同红/绿结果，校验全部交付摘要。
- 本机以qemu-aarch64-static执行原版ARM64 QEMU，实际加载基线/修复/交付模块，SDL dummy、暂停virtio-gpu＋相对鼠标、QMP查询与退出均通过。这项是加载/ABI验证，不替代Wayland实板验证。
- 启动包回归：增加Android专用模块目录测试，先观察红灯，再实现并通过15/15测试。
- 实板候选：正常停止Android、离线FICLONE快照、重新启动；Windows42679、Sway42456、seatd42450未变。`/proc/<Android PID>/maps`确认实际加载此SHA的模块。
- 候选首次输入仅注入REL_X=17，未先点击；guest读到对应 `00000011`，无BTN事件。随后中键及双击ScrollLock各往返一次，再次仅移动仍通过。普通输入不通过ADB；ADB getevent只是只读观察。

## 持久化设计

包：`../native-display/package-20261129-06/`。

- 仅Android单元将 `QEMU_MODULE_DIR` 指向 `/var/lib/osyx/dualos/current/qemu-modules`。
- release内存放修复的ui-sdl.so，其余13个模块使用指向原运行时的符号链接。
- Windows继续用原 `/var/lib/osyx/qemu-sdl-20261129-01/modules`，不重启或替换其运行时。
- 原SDL模块不覆盖；guest kernel/vendor、工作盘路径、内存、网络、HWC、Sway及LT9611均不改。
- 原native-01 release保留；部署前快照与旧extension保存在 `/var/lib/osyx/dualos/backups/pre-sdl-focus-20261129-01/`。

最终持久配置的实板验收状态见 [当前进度](../NATIVE-PROGRESS.md)，不能以此设计说明替代启动后的检查。这个修复不处理Android Binder框架异常、900e、3D加速或整板冷启动。
