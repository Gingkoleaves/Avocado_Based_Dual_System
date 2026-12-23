# 双击 Scroll Lock 唯一切换入口设计

## 目标

Windows 与 Android 之间只允许通过 700ms 内连续释放两次 `Scroll Lock` 切换。单击、鼠标中键及 `Ctrl+Alt+Scroll Lock` 均不得切换。

## 架构

继续由 Sway 捕获 `Scroll_Lock` 的 release 事件，并调用现有 `double-scrolllock.sh`。脚本通过运行时目录中的锁文件和单调启动时间记录两次释放：第二次释放与第一次相差不超过 700ms 时执行 `swaymsg workspace next`，随后清空状态；不新增常驻监听服务。

## 修改范围

- `native-display/sway.conf`：删除 `button2 workspace next` 与 `Ctrl+Alt+Scroll_Lock workspace next`，保留双击绑定。
- `native-display/test_native_units.py`：验证源码和新生成包中只存在双击切换绑定。
- 板卡 `/var/lib/osyx-native-ui/20261129-01/sway/etc/osyx.conf`：同步相同配置并 reload Sway。

## 不变行为

- 双击窗口仍为 700ms。
- 第三次释放作为下一组第一次。
- 文件锁、防并发和畸形状态恢复保持不变。
- 焦点切换后 `native_focus.py` 仍只向新焦点客体发送唤醒键。
- 不重启 Windows、Android 或板卡。

## 验证

1. 离线测试：双击脚本现有三个测试继续通过；打包测试确认生成配置不含备用绑定且仅含一个 `workspace next` 切换入口。
2. 部署验证：reload Sway 后两个客体服务仍 active。
3. 行为验证：单击一次不切换；700ms 内双击切换一次；鼠标中键及 `Ctrl+Alt+Scroll Lock` 不再触发切换。

## 风险控制

部署前保存当前配置副本到 `/run`，reload 失败时立即恢复并再次 reload。所有板端临时验证文件位于 `/run`，验证后删除。
