import os, struct, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from patch_ramdisk import lz4_pack
from kernel_flash import vendor_write
from rom_fstab import report

def entry(name, data):
    f = [0] * 13
    f[1], f[6], f[11] = 0o100644, len(data), len(name) + 1
    head = b"070701" + b"".join(b"%08X" % v for v in f) + name + b"\0"
    return head + bytes(-len(head) % 4) + data + bytes(-len(data) % 4)

fstab = (b"/dev/block/by-name/userdata /data f2fs noatime latemount,formattable\n"
         b"/dev/block/by-name/metadata /metadata ext4 noatime wait,formattable\n"
         b"/dev/block/by-name/misc /misc emmc defaults defaults\n"
         b"/dev/block/by-name/persist /mnt/vendor/persist ext4 noatime wait\n")
header = bytearray(4096)
header[:8] = b"VNDRBOOT"
struct.pack_into("<II", header, 8, 4, 4096)
struct.pack_into("<II", header, 2096, 2128, 0)
struct.pack_into("<IIII", header, 2112, 108, 1, 108, 0)
img = vendor_write(header, [[bytearray(108), lz4_pack(entry(b"first_stage_ramdisk/fstab.qcom", fstab))]], b"", b"")
assert report(img) == ["data f2fs yes", "metadata ext4 yes", "shared /mnt/vendor/persist"], report(img)
print("rom_fstab: ok")
