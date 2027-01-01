#!/usr/bin/env python3
"""Show what a test vendor_boot's fstab expects. usage: rom_fstab.py vendor_boot.img
Prints "data TYPE yes|no" and "metadata TYPE yes|no" (yes = formattable), then "shared /MOUNT"
for other real partitions the fstab mounts. Read-only."""
import re, sys
from patch_ramdisk import lz4_unpack
from kernel_flash import vendor_read

def fstabs(cpio):
    pos = 0
    while pos < len(cpio):
        if cpio[pos] == 0:
            pos += 1
            continue
        head = cpio[pos:pos + 110]
        if len(head) < 110 or head[:6] != b"070701":
            raise ValueError("damaged cpio")
        f = [int(head[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
        data = pos + (110 + f[11] + 3 & ~3)
        name = cpio[pos + 110:pos + 110 + f[11] - 1]
        if name.split(b"/")[-1].startswith(b"fstab") and f[1] & 0o170000 == 0o100000:
            yield cpio[data:data + f[6]].decode("latin-1")
        pos = data + (f[6] + 3 & ~3)

def report(img):
    found, shared = {}, set()
    for _, frag in vendor_read(img)[1]:
        for text in fstabs(lz4_unpack(frag)):
            for line in text.splitlines():
                f = line.split()
                if len(f) < 5 or f[0].startswith("#"):
                    continue
                if f[1] in ("/data", "/metadata"):       # first entry wins, as in fs_mgr
                    found.setdefault(f[1][1:], (f[2], "formattable" in f[4].split(",")))
                elif "/by-name/" in f[0] and f[1] != "/misc":
                    shared.add(f[1])
    if set(found) != {"data", "metadata"}:
        raise ValueError("the fstab has no /data and /metadata entry")
    out = ["%s %s %s" % (n, found[n][0], "yes" if found[n][1] else "no") for n in ("data", "metadata")]
    return out + ["shared " + m for m in sorted(shared)]

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        with open(sys.argv[1], "rb") as f:
            print("\n".join(report(f.read())))
    except (OSError, ValueError) as e:
        sys.exit(f"rom_fstab: {e}")
