# Double Scroll Lock Only Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make 700ms double `Scroll Lock` the sole Windows/Android display-switch trigger.

**Architecture:** Keep the existing Sway release binding and `double-scrolllock.sh` state machine. Remove only the two direct Sway fallback bindings, assert the generated package preserves that contract, then deploy the config and reload Sway without restarting either guest.

**Tech Stack:** Sway configuration, POSIX shell, Python `unittest`, systemd/Sway IPC.

## Global Constraints

- The double-release interval remains 700ms.
- A single release must not switch workspaces.
- Mouse button 2 and `Ctrl+Alt+Scroll Lock` must not switch workspaces.
- Do not restart Windows, Android, or the board.
- Preserve the existing `double-scrolllock.sh` lock and monotonic-time behavior.

---

### Task 1: Enforce the sole-binding contract

**Files:**
- Modify: `native-display/test_native_units.py`
- Modify: `native-display/sway.conf`
- Test: `native-display/test_native_units.py`
- Test: `native-display/test_double_scrolllock.py`

**Interfaces:**
- Consumes: `build_package(recipe: dict, output: Path) -> Path` and `sway.conf` copied to `ui/sway/etc/osyx.conf`.
- Produces: generated Sway config with exactly one `workspace next` trigger: the existing `--release --inhibited Scroll_Lock` command.

- [ ] **Step 1: Add a failing package assertion**

Add to `test_package_contains_native_units_and_no_capture_app` after building the package:

```python
config=(out/'ui/sway/etc/osyx.conf').read_text()
self.assertNotIn('button2 workspace next',config)
self.assertNotIn('Ctrl+Alt+Scroll_Lock workspace next',config)
self.assertEqual(config.count('workspace next'),1)
self.assertIn('bindsym --release --inhibited Scroll_Lock exec',config)
```

- [ ] **Step 2: Run the targeted test and confirm it fails**

Run:

```bash
python3 -I work/dualos-interaction-20261129-01/native-display/test_native_units.py
```

Expected: failure because the generated config still contains the two fallback bindings and three `workspace next` occurrences.

- [ ] **Step 3: Remove the two fallback bindings**

Delete exactly these lines from `native-display/sway.conf`:

```text
bindsym --whole-window button2 workspace next
bindsym --inhibited Ctrl+Alt+Scroll_Lock workspace next
```

Keep the `bindsym --release --inhibited Scroll_Lock exec ... double-scrolllock.sh ... swaymsg workspace next` line unchanged.

- [ ] **Step 4: Run source and package tests**

Run:

```bash
python3 -I work/dualos-interaction-20261129-01/native-display/test_double_scrolllock.py
```

```bash
python3 -I work/dualos-interaction-20261129-01/native-display/test_native_units.py
```

Expected: all tests pass.

### Task 2: Deploy and reload Sway safely

**Files:**
- Source: `native-display/sway.conf`
- Board target: `/var/lib/osyx-native-ui/20261129-01/sway/etc/osyx.conf`
- Temporary backup: `/run/osyx.conf.before-double-scrolllock-only`

**Interfaces:**
- Consumes: SSH access to `root@192.168.77.2` and the live Sway IPC socket in `/run/osyx-wayland`.
- Produces: a live Sway config containing only the double-Scroll-Lock switch binding.

- [ ] **Step 1: Verify the board target matches the expected pre-change bindings**

Check that the live file contains all three current bindings and that Windows/Android services are active. Abort deployment if the live file differs unexpectedly.

- [ ] **Step 2: Back up and install the new config**

Copy the live config to `/run/osyx.conf.before-double-scrolllock-only`, transfer the new source config to a temporary file, and atomically replace the target.

- [ ] **Step 3: Reload Sway with rollback**

Use the live Sway IPC socket and packaged `swaymsg reload`. If reload fails, restore the `/run` backup and reload again.

- [ ] **Step 4: Verify service continuity and loaded bindings**

Confirm `osyx-native-display.service`, `osyx-windows.service`, and `osyx-android.service` remain active. Query Sway bindings and assert neither fallback binding exists while the release binding remains.

### Task 3: Exercise live input behavior

**Files:**
- No persistent file changes.
- Temporary state: `/run/osyx-wayland/osyx-scrolllock.state` and Sway IPC query results.

**Interfaces:**
- Consumes: the live Sway IPC socket and current focused workspace.
- Produces: evidence that one release does nothing, two releases within 700ms switch once, and removed fallback commands are absent.

- [ ] **Step 1: Record the initial focused workspace**

Query Sway workspaces through `swaymsg -t get_workspaces` and record the focused workspace number.

- [ ] **Step 2: Test the helper's single/double behavior without guest restart**

Invoke the deployed `double-scrolllock.sh` directly with packaged `swaymsg workspace next`: once, verify workspace unchanged; invoke a second time within 700ms, verify it changes exactly once.

- [ ] **Step 3: Verify fallback bindings cannot trigger**

Query the loaded Sway bindings and verify no `button2 workspace next` or `Ctrl+Alt+Scroll_Lock workspace next` entry exists. Do not synthesize guest-visible mouse or keyboard input.

- [ ] **Step 4: Final continuity check and cleanup**

Confirm both QEMU identities report `running`, the three display/guest services remain active, and remove the temporary `/run` backup and test state.

## Self-review

- Spec coverage: sole trigger, 700ms behavior, removal of both fallback bindings, package test, live reload, rollback, and no guest restart are covered.
- Placeholder scan: no TBD/TODO or unspecified implementation steps remain.
- Interface consistency: all paths and command responsibilities match existing `native_units.py`, `sway.conf`, and board runtime layout.
