#!/usr/bin/env python3
"""Compile real GBM driver source with host-only device boundary doubles."""
import argparse
import json
import os
import pathlib
import sys
import resource
import subprocess

p = argparse.ArgumentParser()
p.add_argument("source", type=pathlib.Path)
p.add_argument("output", type=pathlib.Path)
p.add_argument("--expect-red", action="store_true")
a = p.parse_args()
variant = pathlib.Path(__file__).resolve().parent.parent
root = variant.parent.parent
android = pathlib.Path(os.environ.get("ANDROID_USERSPACE_ROOT") or sys.exit("Set ANDROID_USERSPACE_ROOT to your Android userspace/toolchain root"))
if not a.output.resolve().is_relative_to(variant):
    p.error("output must be inside this variant")
a.output.mkdir(parents=True, exist_ok=True)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
cmd = ["g++", "-std=c++17", "-O1", "-g", "-DNDEBUG", "-ffunction-sections", "-fdata-sections",
       "-Wl,--gc-sections", "-I"+str(a.source), "-I/usr/include/libdrm",
       "-I"+str(android/"mesa-software-build/sources/mesa-23.0.0/include/android_stub"),
       str(variant/"tests/primary_contract.cpp"), "-ldl", "-o", str(a.output/"primary_contract")]
subprocess.run(cmd, cwd=variant, check=True)
tests = ["virtio2d_allocator", "virtio2d_mapper", "already_not_master", "virgl_allocator",
         "virgl_mapper", "query_failure_allocator", "query_failure_mapper", "query_no_write",
         "other_gpu", "separate_dc_allocator", "separate_dc_mapper", "version_failure",
         "primary_lookup_failure", "primary_open_failure", "drop_master_failure"]
rows = []
for test in tests:
    r = subprocess.run([str(a.output/"primary_contract"), test], cwd=variant, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    print(f"{test}: exit={r.returncode}\n{r.stdout}", end="", flush=True)
    rows.append({"test": test, "exit": r.returncode, "output": r.stdout})
(a.output/"results.json").write_text(json.dumps(rows, indent=2)+"\n")
failed = sum(r["exit"] != 0 for r in rows)
print(f"SUMMARY passed={len(tests)-failed} failed={failed}")
if a.expect_red:
    raise SystemExit(0 if rows[0]["exit"] != 0 and rows[1]["exit"] != 0 else 1)
raise SystemExit(bool(failed))
