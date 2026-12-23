#!/usr/bin/env python3
"""Give the focused Sway workspace guest cores 4-7 and park the hidden guest on cores 1-3."""
import glob
import json
import os
import socket
import struct
import subprocess

VISIBLE = {4, 5, 6, 7}
VISIBLE_SPEC = "4-7"
HIDDEN = {1, 2, 3}
HIDDEN_SPEC = "1-3"
UNITS = {
    "windows": "osyx-windows.service",
    "android": "osyx-android.service",
}
WS = {1: "windows", 2: "android"}
RENDER_MS = 6
CLEAN_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}


def read_exact(sock, count):
    result = bytearray()
    while len(result) < count:
        data = sock.recv(count - len(result))
        if not data:
            raise EOFError("IPC closed")
        result.extend(data)
    return bytes(result)


def read_packet(sock):
    header = read_exact(sock, 14)
    if header[:6] != b"i3-ipc":
        raise ValueError("Invalid IPC header")
    size, kind = struct.unpack("<II", header[6:])
    if size > 1024 * 1024:
        raise ValueError("IPC packet too large")
    return kind, json.loads(read_exact(sock, size))


def send_ipc(sock, kind, payload):
    data = payload if isinstance(payload, bytes) else payload.encode("utf-8")
    sock.sendall(b"i3-ipc" + struct.pack("<II", len(data), kind) + data)
    return read_packet(sock)


def apply(unit, spec, mask):
    """Apply cgroup AllowedCPUs and reset existing thread CPU affinity for a guest service."""
    subprocess.run(
        ["systemctl", "set-property", "--runtime", unit, f"AllowedCPUs={spec}"],
        check=True,
        timeout=15,
        env=CLEAN_ENV,
    )
    out = subprocess.check_output(
        ["systemctl", "show", "-p", "MainPID", "--value", unit],
        timeout=15,
        env=CLEAN_ENV,
        text=True,
    ).strip()
    pid = int(out) if out.isdigit() else 0
    if pid > 0:
        for tid in glob.glob(f"/proc/{pid}/task/*"):
            try:
                os.sched_setaffinity(int(os.path.basename(tid)), mask)
            except OSError:
                pass


def assign(visible):
    """Assign hidden guest to 1-3 first, then visible guest to 4-7."""
    hidden = "android" if visible == "windows" else "windows"
    apply(UNITS[hidden], HIDDEN_SPEC, HIDDEN)
    apply(UNITS[visible], VISIBLE_SPEC, VISIBLE)
    print(f"cpu-focus: {visible}={VISIBLE_SPEC} {hidden}={HIDDEN_SPEC}", flush=True)


def main():
    paths = [p for p in glob.glob("/run/osyx-wayland/sway-ipc.*.sock") if os.path.exists(p)]
    if len(paths) != 1:
        raise RuntimeError(f"Expected one native compositor IPC socket, found {len(paths)}")

    with socket.socket(socket.AF_UNIX) as sock:
        sock.connect(paths[0])

        _, reply = send_ipc(sock, 0, f"output * max_render_time {RENDER_MS}")
        if isinstance(reply, list) and any(not r.get("success", True) for r in reply):
            raise RuntimeError(f"max_render_time command failed: {reply}")

        _, workspaces = send_ipc(sock, 1, b"")
        current = next((w for w in workspaces if w.get("focused")), None)
        num = (current or {}).get("num")
        previous = WS.get(num, "windows")
        assign(previous)

        kind, sub_reply = send_ipc(sock, 2, b'["workspace"]')
        if kind != 2 or not sub_reply.get("success"):
            raise RuntimeError(f"IPC subscription failed: {sub_reply}")

        while True:
            kind, event = read_packet(sock)
            if kind != 0x80000000 or event.get("change") != "focus":
                continue
            target = WS.get((event.get("current") or {}).get("num"))
            if target is None or target == previous:
                continue
            try:
                assign(target)
                previous = target
            except (subprocess.SubprocessError, OSError) as exc:
                print(f"cpu-focus error applying {target}: {exc}", flush=True)


if __name__ == "__main__":
    main()
