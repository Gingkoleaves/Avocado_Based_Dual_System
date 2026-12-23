#!/usr/bin/env python3
"""Rebuild both complete HWC HALs from locked upstream archives, entirely offline.
The output must be a new directory within hwc-source-build/build. The known
missing downstream force-mode helper is reported, not synthesized or hidden.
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

p=argparse.ArgumentParser()
p.add_argument("output",type=pathlib.Path)
a=p.parse_args()
root=pathlib.Path(__file__).resolve().parent.parent
out=a.output.resolve()
if out.exists() or not out.is_relative_to(root/"build"):
    p.error("output must be new and inside hwc-source-build/build")
lock=json.loads((root/"receipts/inputs.lock.json").read_text())
for item in lock["files"]:
    path=pathlib.Path(item["path"])
    if not path.is_absolute(): path=root/path
    if hashlib.sha256(path.read_bytes()).hexdigest()!=item["sha256"]:
        raise SystemExit(f"input hash mismatch: {path}")
out.mkdir(); base=out/"baseline-source"; base.mkdir()
with tarfile.open(root/lock["base_archive"]) as t:
    t.extractall(base,filter="data")
def apply(patch,source):
    with patch.open("rb") as stream:
        subprocess.run(["patch","--batch","--fuzz=0","-p1","-d",str(source)],stdin=stream,cwd=root,check=True)
for name in lock["upstream_patches"]:
    apply(pathlib.Path(name),base)
fixed=out/"candidate-source"; shutil.copytree(base,fixed)
apply(root/lock["fix_patch"],fixed)
android = pathlib.Path(os.environ.get("ANDROID_USERSPACE_ROOT") or sys.exit("Set ANDROID_USERSPACE_ROOT to your Android userspace/toolchain root"))
strip=android/"mesa-software-build/toolchain/android-ndk-r25c/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip"
for name,source in [("baseline",base),("candidate",fixed)]:
    cmd=[sys.executable,"-I",str(root/"scripts/run_contract.py"),str(source),str(out/("host-"+name))]
    if name=="baseline": cmd.append("--expect-red")
    subprocess.run(cmd,cwd=root,check=True)
    target=out/("android-"+name)
    subprocess.run([sys.executable,"-I",str(root/"scripts/build_android.py"),str(source),str(target)],cwd=root,check=True)
    artifacts=out/"artifacts"/name; artifacts.mkdir(parents=True)
    lib=artifacts/"hwcomposer.drm_gd.so"
    subprocess.run([str(strip),"--strip-debug","-o",str(lib),str(target/lib.name)],cwd=root,check=True)
    subprocess.run([sys.executable,"-I",str(root/"scripts/validate_abi.py"),str(lib),str(artifacts/"abi.json"),
                    "--allow-known-internal-export-difference"],cwd=root,check=True)
    (artifacts/"SHA256SUMS").write_text(hashlib.sha256(lib.read_bytes()).hexdigest()+"  "+lib.name+"\n")
print("REBUILD_OK_WITH_DOCUMENTED_INTERNAL_EXPORT_DIFFERENCE",out)
