"""Add an isolated Windows NIC and read-only signed-driver media to the pinned recipe."""
import copy


def configure(recipe, driver_iso):
    result = copy.deepcopy(recipe)
    args = result['guests']['windows']['args']
    if '-nic' not in args or args[args.index('-nic') + 1] != 'none' or '-netdev' in args:
        raise ValueError('Unexpected existing network configuration')
    index = args.index('-nic')
    args[index:index + 2] = [
        '-netdev', 'user,id=winwifi',
        '-device', 'virtio-net-pci,id=winwifi0,netdev=winwifi,bus=pcie.0,addr=0x4,disable-legacy=on,mac=52:54:00:12:34:57,romfile=',
    ]
    if driver_iso is not None:
        args.extend([
            '-drive', 'file=' + driver_iso + ',format=raw,if=none,id=win-net-drivers,media=cdrom,readonly=on',
            '-device', 'usb-storage,drive=win-net-drivers,bus=usb.0',
        ])
    return result
