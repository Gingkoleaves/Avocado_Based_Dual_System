#!/usr/bin/env python3
"""Run the real HWC2 dispatch/display/DRM source on host with no device access.
Android GraphicBufferMapper metadata is excluded only from this host test; the
production build retains it and uses real libui. The tests never import buffers.
"""
import argparse
import ast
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
root = pathlib.Path(__file__).resolve().parent.parent
if not a.output.resolve().is_relative_to(root):
    p.error("output outside hwc-source-build")
a.output.mkdir(parents=True, exist_ok=True)
resource.setrlimit(resource.RLIMIT_CORE, (0,0))
android = pathlib.Path(os.environ.get("ANDROID_USERSPACE_ROOT") or sys.exit("Set ANDROID_USERSPACE_ROOT to your Android userspace/toolchain root"))
mapper = root.parent/"mapper-source-build"
incs = [a.source, android/"mesa-software-build/sources/mesa-23.0.0/include/android_stub",
        mapper/"source/headers-hardware-android13", mapper/"source/headers-sync-android13",
        root/"source/vndk33-headers/system/core/libutils/include",
        root/"source/vndk33-headers/system/libbase/include",
        android/"mesa-software-build/sources/libdrm-2.4.114/android", pathlib.Path("/usr/include/libdrm")]
flags = ["-std=c++17", "-O2", "-g", "-fno-rtti", "-DNDEBUG", "-D__ANDROID_API__=33",
         "-isystem", "/usr/include/c++/11", "-isystem", "/usr/include/x86_64-linux-gnu/c++/11",
         "-isystem", "/usr/include/c++/11/backward",
         "-DHWC2_INCLUDE_STRINGIFICATION", "-DHWC2_USE_CPP11", "-ffunction-sections", "-fdata-sections",
         "-include", str(root/"tests/host_compat.h")]
flags += ["-I"+str(i) for i in incs]
parsed = ast.parse((root/"scripts/build_android.py").read_text())
sources = next(ast.literal_eval(n.value) for n in parsed.body if isinstance(n, ast.Assign)
               and any(isinstance(t,ast.Name) and t.id=="sources" for t in n.targets))
sources = [a.source/s for s in sources if s not in
           ("hwc2_device/hwc2_device.cpp", "bufferinfo/BufferInfoMapperMetadata.cpp")]
sources.append(root/"tests/client_target_contract.cpp")
objects = []
for i, source in enumerate(sources):
    obj = a.output/(str(i)+".o")
    subprocess.run(["clang++"]+flags+["-c", str(source), "-o", str(obj)], cwd=root, check=True)
    objects.append(str(obj))
exe = a.output/"client_target_contract"
subprocess.run(["g++", "-Wl,--gc-sections"]+objects+["-ldrm", "-ldl", "-pthread", "-o", str(exe)], cwd=root, check=True)
tests = ["bgra_requested", "rgba_supported", "both_prefer_rgba", "not_validated",
         "bad_display", "no_client", "headless", "bgra_srgb_support", "mandatory_rgba_unknown",
         "invalid_dimensions", "unsupported_dataspace", "no_supported_target", "missing_primary"]
rows=[]
for test in tests:
    r = subprocess.run([str(exe),test], cwd=root, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    rows.append({"test":test,"exit":r.returncode,"output":r.stdout})
    print(f"{test}: exit={r.returncode}\n{r.stdout}",end="",flush=True)
(a.output/"results.json").write_text(json.dumps(rows,indent=2)+"\n")
failed=sum(x["exit"]!=0 for x in rows)
print(f"SUMMARY passed={len(tests)-failed} failed={failed}")
if a.expect_red:
    raise SystemExit(0 if rows[0]["exit"]!=0 else 1)
raise SystemExit(bool(failed))
