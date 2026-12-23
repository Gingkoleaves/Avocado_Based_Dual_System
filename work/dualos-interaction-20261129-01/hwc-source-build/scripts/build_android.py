#!/usr/bin/env python3
"""Build the complete pinned GloDroid HWC2 shared HAL, without HWC3/YAGI plugin targets.
Uses source lists and flags from meson.build. No device access/install/SDK mutation.
"""
import argparse
import hashlib
import json
import os
import pathlib
import sys
import subprocess

p = argparse.ArgumentParser()
p.add_argument("source", type=pathlib.Path)
p.add_argument("output", type=pathlib.Path)
a = p.parse_args()
root = pathlib.Path(__file__).resolve().parent.parent
if not a.output.resolve().is_relative_to(root):
    p.error("output outside hwc-source-build")
a.output.mkdir(parents=True, exist_ok=True)
android = pathlib.Path(os.environ.get("ANDROID_USERSPACE_ROOT") or sys.exit("Set ANDROID_USERSPACE_ROOT to your Android userspace/toolchain root"))
chain = android/"mesa-software-build/toolchain"
llvm = chain/"android-ndk-r25c/toolchains/llvm/prebuilt/linux-x86_64"
cxx = llvm/"bin/aarch64-linux-android33-clang++"
h = root/"source/vndk33-headers"
include_paths = [
    "frameworks/native/libs/ui/include_vndk", "frameworks/native/libs/ui/include_types",
    "frameworks/native/libs/ui/include", "frameworks/native/libs/math/include", "frameworks/native/libs/nativebase/include",
    "frameworks/native/libs/nativewindow/include", "hardware/libhardware/include",
    "system/core/libsystem/include", "system/core/libcutils/include",
    "system/core/libutils/include", "system/core/libsync/include", "system/logging/liblog/include_vndk",
    "system/libbase/include", "system/libhidl/base/include", "system/libhidl/transport/include",
    "system/libhwbinder/include", "system/libfmq/base", "system/libfmq/include", "frameworks/native/libs/binder/ndk/include_cpp",
    "frameworks/native/libs/binder/ndk/include_ndk", "frameworks/native/libs/binder/ndk/include_platform",
]
incs = [a.source] + [h/i for i in include_paths]
incs += sorted((h/"generated-headers/hardware/interfaces/graphics/common").glob("*/*/gen"))
incs += sorted((h/"generated-headers/hardware/interfaces/graphics/common/aidl").glob("*/gen/include"))
# HWC includes both drm/foo.h and libdrm's top-level xf86drm.h.
incs += [h/"external/libdrm", android/"mesa-software-build/sources/libdrm-2.4.114"]
incs += [android/"mesa-software-build/sources/libdrm-2.4.114/include/drm",
         android/"mesa-software-build/sources/libdrm-2.4.114/android"]
flags = ["-std=c++17", "-O2", "-g", "-DNDEBUG", "-DANDROID", "-fPIC", "-fno-rtti",
         "-D_GNU_SOURCE", "-D_FILE_OFFSET_BITS=64", "-D_LIBCPP_ABI_NAMESPACE=__1",
         "-D_LIBCPP_ABI_VERSION=1", "-DUSE_IMAPPER4_METADATA_API",
         "-DHWC2_INCLUDE_STRINGIFICATION", "-DHWC2_USE_CPP11", "-ffunction-sections", "-fdata-sections",
         "-ffile-prefix-map="+str(a.source)+"=/usr/src/drm-hwc-gd",
         "-fdebug-compilation-dir=/usr/src/drm-hwc-gd"]
flags += ["-I"+str(i) for i in incs if i.is_dir()]
sources = [
    "compositor/DrmKmsPlan.cpp", "compositor/FlatteningController.cpp", "compositor/CompositorBase.cpp",
    "compositor/CompositorClassic.cpp", "compositor/CompositorSunxi.cpp",
    "drm/DrmAtomicStateManager.cpp", "drm/DrmConnector.cpp", "drm/DrmCrtc.cpp", "drm/DrmDevice.cpp",
    "drm/DrmDisplayPipeline.cpp", "drm/DrmEncoder.cpp", "drm/DrmFbImporter.cpp", "drm/DrmMode.cpp",
    "drm/DrmPlane.cpp", "drm/DrmProperty.cpp", "drm/ResourceManager.cpp", "drm/UEventListener.cpp", "drm/VSyncWorker.cpp",
    "bufferinfo/legacy/BufferInfoLibdrm.cpp", "bufferinfo/BufferInfoGetter.cpp",
    "bufferinfo/BufferInfoMapperMetadata.cpp", "bufferinfo/BufferInfoYagi.cpp",
    "hwc2_device/hwc2_device.cpp", "hwc2_device/DrmHwcTwo.cpp", "hwc2_device/HwcDisplayConfigs.cpp",
    "hwc2_device/HwcDisplay.cpp", "hwc2_device/HwcLayer.cpp",
]
commands, objects = [], []
for rel in sources:
    obj = a.output/(rel.replace("/", "_")+".o")
    cmd = [str(cxx)] + flags + ["-c", str(a.source/rel), "-o", str(obj)]
    print("BUILD", rel, flush=True)
    commands.append(cmd)
    (a.output/"commands.json").write_text(json.dumps(commands, indent=2)+"\n")
    subprocess.run(cmd, cwd=root, check=True)
    objects.append(str(obj))
libs = [android/"apex33-reference/tree/lib64/libcutils.so", chain/"android-libs/libdrm.so",
        android/"apex33-reference/tree/lib64/libhardware.so", chain/"android-libs/libsync-runtime.so",
        android/"apex33-reference/tree/lib64/libui.so", android/"apex33-reference/tree/lib64/libutils.so",
        android/"apex33-reference/tree/lib64/libc++.so"]
elf = a.output/"hwcomposer.drm_gd.so"
cmd = [str(cxx), "-shared", "-nostdlib++", "-Wl,--no-undefined", "-Wl,--as-needed",
       "-Wl,-z,relro,-z,now", "-Wl,--build-id=sha1", "-Wl,--gc-sections", "-Wl,-soname,hwcomposer.drm.so"]
cmd += objects + [str(x) for x in libs] + ["-llog", "-ldl", "-o", str(elf)]
commands.append(cmd)
(a.output/"commands.json").write_text(json.dumps(commands, indent=2)+"\n")
subprocess.run(cmd, cwd=root, check=True)
receipt = {"source": str(a.source), "output": str(elf), "sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
           "libs": [{"path": str(x), "sha256": hashlib.sha256(x.read_bytes()).hexdigest()} for x in libs],
           "source_revision_match_to_original": "UNPROVEN", "device_tested": False,
           "compiler": subprocess.check_output([str(cxx), "--version"], text=True)}
(a.output/"build-receipt.json").write_text(json.dumps(receipt, indent=2)+"\n")
print(json.dumps(receipt, indent=2))
