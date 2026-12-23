#!/usr/bin/env python3
"""Static HAL ABI/dependency check. Reports all export differences, not runtime success."""
import argparse
import hashlib
import json
import os
import pathlib
import sys
import re
import subprocess

p=argparse.ArgumentParser()
p.add_argument("candidate",type=pathlib.Path)
p.add_argument("output",type=pathlib.Path)
p.add_argument("--allow-known-internal-export-difference", action="store_true",
               help="Acknowledge the missing downstream force-mode helper; strict passed remains false")
a=p.parse_args()
android = pathlib.Path(os.environ.get("ANDROID_USERSPACE_ROOT") or sys.exit("Set ANDROID_USERSPACE_ROOT to your Android userspace/toolchain root"))
original=android/"generic-hal-reference/vendor-tree/lib64/hw/hwcomposer.drm_gd.so"
chain=android/"mesa-software-build/toolchain"
ndklibs=chain/"android-ndk-r25c/toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-linux-android/33"
providers={n:android/"apex33-reference/tree/lib64"/n for n in
           ["libcutils.so","libhardware.so","libui.so","libutils.so","libc++.so"]}
providers.update({"libdrm.so":chain/"android-libs/libdrm.so", "libsync.so":chain/"android-libs/libsync-runtime.so"})
providers.update({n:ndklibs/n for n in ["libc.so","libdl.so","liblog.so","libm.so"]})
def run(*cmd): return subprocess.check_output(cmd,text=True)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def symbols(p):
    d={}
    for line in run("readelf","--dyn-syms","--wide",str(p)).splitlines():
        f=line.split()
        if len(f)<8 or not f[0].rstrip(":").isdigit(): continue
        d[f[7].split("@")[0]]={"name":f[7],"type":f[3],"bind":f[4],"ndx":f[6],"size":int(f[2])}
    return d
def defined(s): return {k:v for k,v in s.items() if v["ndx"]!="UND"}
def needed(p): return re.findall(r"\(NEEDED\).*\[(.*?)\]",run("readelf","-d",str(p)))
old,new=symbols(original),symbols(a.candidate)
od,nd=defined(old),defined(new)
missing_strong=sorted(k for k,v in od.items() if v["bind"]=="GLOBAL" and k not in nd)
missing_weak=sorted(k for k,v in od.items() if v["bind"]=="WEAK" and k not in nd)
added=sorted(nd.keys()-od.keys())
types=sorted(k for k in od.keys()&nd.keys() if od[k]["type"]!=nd[k]["type"])
objects=sorted(k for k in od.keys()&nd.keys() if od[k]["type"]=="OBJECT" and od[k]["bind"]=="GLOBAL" and od[k]["size"]!=nd[k]["size"])
needs=needed(a.candidate)
exports={k:defined(symbols(v)) for k,v in providers.items()}
unresolved=[]; resolved={}
for k,v in new.items():
    if v["ndx"]!="UND": continue
    ver=v["name"].split("@",1)[1] if "@" in v["name"] else None
    found=[n for n in needs if k in exports.get(n,{}) and (ver is None or exports[n][k]["name"].split("@")[-1]==ver)]
    resolved[v["name"]]=found
    if not found and v["bind"]!="WEAK": unresolved.append(v["name"])
header=run("readelf","-h",str(a.candidate)); dyn=run("readelf","-d",str(a.candidate)); ph=run("readelf","-lW",str(a.candidate))
checks={"aarch64_elf64_shared":"AArch64" in header and "ELF64" in header and "DYN (Shared object file)" in header,
        "original_soname":"[hwcomposer.drm.so]" in dyn,
        "same_needed_set":set(needs)==set(needed(original)),
        "original_strong_exports_retained":not missing_strong,
        "HMI_layout_size":nd.get("HMI",{}).get("size")==od["HMI"]["size"],
        "symbol_types_and_global_object_sizes":not types and not objects,
        "no_ndk_runtime":"__ndk1" not in str(new) and "libc++_shared.so" not in needs,
        "all_strong_imports_resolved":not unresolved,
        "no_rpath_textrel":not any(s in dyn for s in ["(RPATH)","(RUNPATH)","(TEXTREL)"]),
        "non_executable_stack":bool(re.search(r"GNU_STACK.*\bRW\s",ph))}
loader_passed = all(v for k,v in checks.items() if k != "original_strong_exports_retained")
known_difference = missing_strong == ["_ZN7android10HwcDisplay28ChoseForcedOrPreferredConfigEv"]
accepted_known_difference = a.allow_known_internal_export_difference and loader_passed and known_difference
receipt={"passed":all(checks.values()),"checks":checks,
         "loader_contract_passed":loader_passed,
         "accepted_known_internal_export_difference":accepted_known_difference,
         "missing_downstream_behavior":"vendor.hwc.drm.force_mode / ro.boot.hwc.force_mode parsing is absent; preferred-mode selection only",
         "original":{"path":str(original),"sha256":sha(original)},"candidate":{"path":str(a.candidate),"sha256":sha(a.candidate)},
         "original_needed":needed(original),"candidate_needed":needs,
         "missing_strong_exports":missing_strong,"missing_weak_exports":missing_weak,"added_exports":added,
         "symbol_type_changes":types,"global_object_size_changes":objects,
         "unresolved_strong_imports":unresolved,"import_providers":resolved,
         "providers":{k:{"path":str(v),"sha256":sha(v),"ndk_link_stub":v.parent==ndklibs} for k,v in providers.items()},
         "limits":["Original exact source revision is not established.","C++ symbol/size checks are not proof of all private layouts.","No device loader, frame allocation or displayed pixel-color test performed here."]}
a.output.write_text(json.dumps(receipt,indent=2)+"\n")
print(json.dumps({"strict_passed":receipt["passed"], "loader_contract_passed":loader_passed,
                  "accepted_known_internal_export_difference":accepted_known_difference,
                  "checks":checks,"missing_strong":missing_strong,"missing_weak":missing_weak,"added_exports":added,"unresolved":unresolved},indent=2))
raise SystemExit(not (receipt["passed"] or accepted_known_difference))
