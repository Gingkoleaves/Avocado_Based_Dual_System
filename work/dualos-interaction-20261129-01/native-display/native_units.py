"""Native dual-guest service configuration; reuse the validated driver/stop helpers."""
import copy
import hashlib
import json
import shutil
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent
LEGACY=HERE.parents[1]/'avocado-rubikpi3-kvm-20261124-01/hdmi-display/autostart-20261128-01/build_package.py'
spec=importlib.util.spec_from_file_location('_legacy_package',LEGACY)
legacy=importlib.util.module_from_spec(spec);spec.loader.exec_module(legacy)
CURRENT='/var/lib/osyx/dualos/current'
CORE='/var/lib/osyx/guest-tools/debian-arm64-runtime/usr/lib/aarch64-linux-gnu'
SDL='/var/lib/osyx/qemu-sdl-20261129-01'
UI='/var/lib/osyx-native-ui/20261129-01'
UI_LIBS=f'{UI}/core-lib:{UI}/qemu-sdl/lib:{UI}/sway/lib'
UI_LOADER=f'{UI}/core-lib/ld-linux-aarch64.so.1 --library-path {UI_LIBS}'
GUEST_ENV={
    'SDL_VIDEODRIVER':'wayland','SDL_RENDER_DRIVER':'software',
    'SDL_FRAMEBUFFER_ACCELERATION':'opengles2','SDL_VIDEO_WAYLAND_ALLOW_LIBDECOR':'0',
    'XKB_CONFIG_ROOT':f'{SDL}/share/X11/xkb',
    '__EGL_VENDOR_LIBRARY_FILENAMES':f'{SDL}/share/glvnd/egl_vendor.d/50_mesa.json',
    'LIBGL_ALWAYS_SOFTWARE':'1','GALLIUM_DRIVER':'llvmpipe','MESA_SHADER_CACHE_DISABLE':'true',
}

def replace_once(args, old, new):
    if args.count(old)!=1:raise ValueError('Unexpected baseline argument: '+old)
    args[args.index(old)]=new

def native_recipe(original):
    recipe=copy.deepcopy(original)
    recipe.pop('expected_boot_id',None)
    recipe['qemu_module_dir']=SDL+'/modules'
    for name in ('windows','android'):
        args=recipe['guests'][name]['args']
        if args[args.index('-accel')+1]!='kvm':raise ValueError('KVM required')
        i=args.index('-display')+1
        if args[i]!='none':raise ValueError('Expected baseline display=none')
        args[i]='sdl,gl=off,window-close=off'
        args.append('-full-screen')
        replace_once(args,CORE,CORE+':'+SDL+'/lib')
        disk=f'/var/lib/osyx/guests/{name}/working.qcow2'
        matches=[i for i,a in enumerate(args) if disk in a]
        if len(matches)!=1:raise ValueError('Unexpected working disk')
        filename='stable-working.qcow2'
        i=matches[0];args[i]=args[i].replace(disk,f'/var/lib/osyx/guests/{name}/{filename}')
    w=recipe['guests']['windows']['args']
    replace_once(w,'ramfb','virtio-gpu-pci,id=wingpu,bus=pcie.0,addr=0x2,disable-legacy=on,xres=1920,yres=1080,romfile=')
    replace_once(w,'if=pflash,format=raw,unit=1,file=/var/lib/osyx/guests/windows/vars.fd',
                 'if=pflash,format=raw,unit=1,file=/var/lib/osyx/guests/windows/stable-vars.fd')
    a=recipe['guests']['android']['args']
    replace_once(a,'/var/lib/osyx/guests/android/inputs/Image',CURRENT+'/android-kernel/Image')
    memory=a.index('-m')+1
    if a[memory]!='2048':raise ValueError('Unexpected Android baseline memory')
    a[memory]='2560'
    replace_once(a,'virtio-gpu-device,bus=virtio-mmio-bus.7,xres=720,yres=1280',
                 'virtio-gpu-device,bus=virtio-mmio-bus.7,xres=1920,yres=1080')
    a.extend(['-device','virtio-keyboard-device,bus=virtio-mmio-bus.10',
              '-device','virtio-mouse-device,bus=virtio-mmio-bus.11'])
    return recipe

def build_package(recipe, output):
    output=Path(output)
    output.mkdir(parents=True,exist_ok=False)
    release=output/'release';release.mkdir()
    (release/'recipe.json').write_text(json.dumps(recipe,indent=2)+'\n')
    for name in ('boot.py','driver.json'):
        shutil.copy2(legacy.HERE/name,release/name)
    stop_helper=(release/'boot.py').read_text()
    anchor='deadline = time.monotonic() + 100'
    assert stop_helper.count(anchor)==1
    (release/'boot.py').write_text(stop_helper.replace(anchor,"deadline = time.monotonic() + (300 if name == 'windows' else 100)"))
    module=legacy.HERE.parent/'lt9611-module-build-01/artifacts/portb/lontium-lt9611.ko'
    shutil.copy2(module,release/'lontium-lt9611.ko')
    shutil.copy2(HERE/'native_focus.py',release/'native_focus.py')
    # Keep the original runtime intact; only Android selects this module set.
    candidate=HERE.parent/'native-sdl-build/artifacts/ui-sdl.so'
    expected='65d9f6ec53d1f30398f0945abb0038dcbe84b47f32a805b1216ca979a85c7cc8'
    if hashlib.sha256(candidate.read_bytes()).hexdigest()!=expected:
        raise ValueError('Unexpected SDL focus-fix module')
    modules=release/'qemu-modules';modules.mkdir()
    for original in sorted((HERE.parent/'qemu-sdl/runtime/modules').glob('*.so')):
        if original.name!='ui-sdl.so':
            (modules/original.name).symlink_to(SDL+'/modules/'+original.name)
    shutil.copy2(candidate,modules/'ui-sdl.so')
    kernel_source=HERE.parent/'stability-20261129-01/kernel-candidate-02'
    kernel_sha='8ca83d60d3b85623bf78a6bd03a717ef45388c469f690c29e36d0b215144b79a'
    kernel_meta=json.loads((kernel_source/'receipt.json').read_text())
    if (hashlib.sha256((kernel_source/'Image').read_bytes()).hexdigest()!=kernel_sha
            or kernel_meta['image_sha256']!=kernel_sha or not kernel_meta['module_sig_force']
            or kernel_meta['private_key_exported']):
        raise ValueError('Unexpected Android stability kernel')
    kernel=release/'android-kernel';kernel.mkdir()
    for name in ('Image','receipt.json'):shutil.copy2(kernel_source/name,kernel/name)
    (release/'native-users.conf').write_text('u osyx-ui - "OSYX native display" /nonexistent /sbin/nologin\n')
    usr=output/'extension/usr/lib'
    unitdir=usr/'systemd/system';unitdir.mkdir(parents=True)
    for name,text in render_units(recipe).items():(unitdir/name).write_text(text)
    wants=unitdir/'multi-user.target.wants';wants.mkdir()
    (wants/'osyx-dualos.target').symlink_to('../osyx-dualos.target')
    (usr/'modprobe.d').mkdir()
    (usr/'modprobe.d/90-osyx-dualos.conf').write_text('blacklist lontium_lt9611\n')
    (usr/'extension-release.d').mkdir()
    (usr/'extension-release.d/extension-release.osyx-dualos').write_text(
        'ID=avocado\nVERSION_ID=2026.79\nARCHITECTURE=arm64\nSYSEXT_SCOPE="initrd system"\n')
    ui=output/'ui/sway';(ui/'bin').mkdir(parents=True);(ui/'etc').mkdir()
    for name in ('notify-ready.sh','double-scrolllock.sh'):
        shutil.copy2(HERE/name,ui/'bin'/name);(ui/'bin'/name).chmod(0o755)
    shutil.copy2(HERE/'sway.conf',ui/'etc/osyx.conf')
    manifest={'files':{},'symlinks':{}}
    for path in sorted(output.rglob('*')):
        name=path.relative_to(output).as_posix()
        if path.is_symlink():manifest['symlinks'][name]=str(path.readlink())
        elif path.is_file():manifest['files'][name]=hashlib.sha256(path.read_bytes()).hexdigest()
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return output


def render_units(recipe):
    units=legacy.render_units(recipe)
    del units['osyx-display.service']
    units['osyx-dualos.target']=units['osyx-dualos.target'].replace(' osyx-display.service',' osyx-seatd.service osyx-native-display.service osyx-native-focus.service')
    for name in ('windows','android'):
        key='osyx-'+name+'.service';s=units[key]
        s=s.replace('Requires=osyx-dualos-driver.service','Requires=osyx-dualos-driver.service osyx-native-display.service')
        s=s.replace('After=osyx-dualos-driver.service','After=osyx-dualos-driver.service osyx-native-display.service')
        s=s.replace('Type=exec\n','Type=exec\nEnvironmentFile=/run/osyx-wayland/guest.env\n')
        s+=''.join(f'Environment={k}={v}\n' for k,v in GUEST_ENV.items())
        if name=='windows':s=s.replace('TimeoutStopSec=130','TimeoutStopSec=330')
        if name=='android':
            s=s.replace('Environment=QEMU_MODULE_DIR='+recipe['qemu_module_dir'],
                        'Environment=QEMU_MODULE_DIR='+CURRENT+'/qemu-modules')
        units[key]=s
    units['osyx-android-adb.service']=units['osyx-android-adb.service'].replace(
        'Prepare Android display transport entirely on the board','Prepare loopback Android maintenance endpoint (not display or normal input)')
    units['osyx-seatd.service']=f'''[Unit]
Description=OSYX native display device broker
Requires=osyx-dualos-driver.service
After=osyx-dualos-driver.service
RequiresMountsFor=/var/lib/osyx-native-ui /var/lib/osyx/dualos
PartOf=osyx-dualos.target

[Service]
Type=exec
ExecStartPre=/usr/bin/systemd-sysusers {CURRENT}/native-users.conf
ExecStart={UI_LOADER} {UI}/sway/bin/seatd -g osyx-ui -l error
ExecStartPost=/usr/bin/timeout 20 /bin/sh -c 'until [ -S /run/seatd.sock ]; do sleep 0.1; done'
Restart=on-failure
RestartSec=3
TimeoutStartSec=30
TimeoutStopSec=15
'''
    units['osyx-native-display.service']=f'''[Unit]
Description=OSYX native Wayland DRM/KMS display and input
Requires=osyx-seatd.service
After=osyx-seatd.service
Conflicts=osyx-display.service osyx-hdmi-goal.service getty@tty1.service
RequiresMountsFor=/var/lib/osyx-native-ui /var/lib/osyx/dualos
PartOf=osyx-dualos.target

[Service]
Type=notify
NotifyAccess=all
User=osyx-ui
RuntimeDirectory=osyx-wayland
RuntimeDirectoryMode=0700
StandardInput=tty
TTYPath=/dev/tty1
TTYReset=yes
StandardOutput=journal
StandardError=journal
Environment=XDG_RUNTIME_DIR=/run/osyx-wayland
Environment=WLR_BACKENDS=drm,libinput
Environment=WLR_RENDERER=pixman
Environment=WLR_DRM_DEVICES=/dev/dri/card0
Environment=LIBSEAT_BACKEND=seatd
Environment=SEATD_SOCK=/run/seatd.sock
Environment=XKB_CONFIG_ROOT={UI}/qemu-sdl/share/X11/xkb
Environment=FONTCONFIG_FILE={UI}/sway/etc/fonts/fonts.conf
Environment=FONTCONFIG_PATH={UI}/sway/etc/fonts
Environment=LIBINPUT_QUIRKS_DIR={UI}/sway/share/libinput
Environment=XDG_CONFIG_HOME={UI}/sway/etc/xdg
Environment=XCURSOR_PATH={UI}/sway/share/icons
Environment=XDG_CACHE_HOME=/run/osyx-wayland/cache
ExecStart={UI_LOADER} {UI}/sway/bin/sway --config {UI}/sway/etc/osyx.conf
Restart=on-failure
RestartSec=3
TimeoutStartSec=45
TimeoutStopSec=15
'''
    units['osyx-native-focus.service']=f'''[Unit]
Description=Wake focused guests through virtual HID (no frame capture)
Requires=osyx-native-display.service
After=osyx-native-display.service
PartOf=osyx-dualos.target

[Service]
Type=exec
Environment=LD_LIBRARY_PATH={legacy.LIBS}
ExecStart={legacy.PYTHON} -I {CURRENT}/native_focus.py
Restart=on-failure
RestartSec=2
TimeoutStopSec=5
'''
    return units
