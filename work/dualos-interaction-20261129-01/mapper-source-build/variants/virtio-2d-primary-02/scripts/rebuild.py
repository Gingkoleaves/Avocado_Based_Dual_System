#!/usr/bin/env python3
"""Offline rebuild of the additive virtio-2D variant; never modifies prior artifacts.
Run with python3 -I. Output must be a new directory within this variant's build/.
"""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile

p = argparse.ArgumentParser()
p.add_argument("output", type=pathlib.Path)
a = p.parse_args()
variant = pathlib.Path(__file__).resolve().parent.parent
root = variant.parent.parent
out = a.output.resolve()
if out.exists() or not out.is_relative_to(variant/"build"):
    p.error("output must be new and inside variant/build")
parent_lock = json.loads((root/"receipts/inputs.lock.json").read_text())
lock = json.loads((variant/"receipts/inputs.lock.json").read_text())
for parent, records in [(root, parent_lock["files"]), (variant, lock["files"])]:
    for item in records:
        path = pathlib.Path(item["path"])
        if not path.is_absolute():
            path = parent/path
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise SystemExit(f"input hash mismatch: {path}")
out.mkdir()
base = out/"baseline-source"
base.mkdir()
with tarfile.open(root/parent_lock["base_archive"]) as t:
    t.extractall(base, filter="data")

def apply(patch, source):
    with patch.open("rb") as stream:
        subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-d", str(source)],
                       stdin=stream, cwd=variant, check=True)
for rel in parent_lock["upstream_patches"]:
    apply(root/rel, base)
apply(root/parent_lock["fix_patch"], base)
fixed = out/"candidate-source"
shutil.copytree(base, fixed)
apply(variant/lock["fix_patch"], fixed)
for name, source in [("baseline", base), ("candidate", fixed)]:
    cmd = [sys.executable, "-I", str(variant/"scripts/run_primary_contract.py"), str(source),
           str(out/("host-primary-"+name))]
    if name == "baseline":
        cmd.append("--expect-red")
    subprocess.run(cmd, cwd=variant, check=True)
android = pathlib.Path(os.environ.get("ANDROID_USERSPACE_ROOT") or sys.exit("Set ANDROID_USERSPACE_ROOT to your Android userspace/toolchain root"))
headers = android/"mesa-software-build/sources/mesa-23.0.0/include/android_stub"
subprocess.run([sys.executable, "-I", str(root/"scripts/run_contract.py"), str(fixed),
                str(out/"host-mapper-candidate"), "--android-headers", str(headers)], cwd=variant, check=True)
android_out = out/"android-candidate"
subprocess.run([sys.executable, "-I", str(root/"scripts/build_android.py"), str(fixed),
                str(android_out)], cwd=variant, check=True)
artifacts = out/"artifacts"
artifacts.mkdir()
lib = artifacts/"libminigbm_gralloc_gd.so"
strip = android/"mesa-software-build/toolchain/android-ndk-r25c/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip"
subprocess.run([str(strip), "--strip-debug", "-o", str(lib), str(android_out/lib.name)], cwd=variant, check=True)
subprocess.run([sys.executable, "-I", str(root/"scripts/validate_abi.py"), str(lib),
                str(artifacts/"abi.json")], cwd=variant, check=True)
(artifacts/"SHA256SUMS").write_text(hashlib.sha256(lib.read_bytes()).hexdigest()+"  "+lib.name+"\n")
print("REBUILD_OK", out)
