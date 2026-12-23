# Stage 2 Latency Tuning Rollback

If latency tuning causes regressions or needs to be removed completely (do **NOT** use `systemctl revert`, as that creates `/etc` whiteouts inside the overlay over confext files), run these commands on the Rubik Pi 3 as `root`:

```sh
systemctl stop osyx-cpu-focus.service osyx-latency-cpufreq.service
SWAYSOCK=$(ls /run/osyx-wayland/sway-ipc.*.sock | head -n 1) \
  /var/lib/osyx-native-ui/20261129-01/core-lib/ld-linux-aarch64.so.1 \
  --library-path /var/lib/osyx-native-ui/20261129-01/core-lib:/var/lib/osyx-native-ui/20261129-01/qemu-sdl/lib:/var/lib/osyx-native-ui/20261129-01/sway/lib \
  /var/lib/osyx-native-ui/20261129-01/sway/bin/swaymsg 'output * max_render_time off'
systemctl set-property --runtime osyx-windows.service AllowedCPUs="3 6 7"
systemctl set-property --runtime osyx-android.service AllowedCPUs="2 4 5"
rm -rf /var/lib/confexts/osyx-latency-tune /var/lib/osyx/latency-tune
systemd-confext refresh
systemctl daemon-reload
```
