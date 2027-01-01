#!/usr/bin/env python3
"""Copy a TEST vendor_boot (v4) without androidboot.init_fatal_reboot_target."""
import struct, sys
KEY = "androidboot.init_fatal_reboot_target"

def strip(image):
    img = bytearray(image)
    if img[:8] != b"VNDRBOOT" or struct.unpack_from("<I", img, 8)[0] != 4:
        raise ValueError("not a vendor_boot v4 image")
    page = struct.unpack_from("<I", img, 12)[0]
    ramdisk = struct.unpack_from("<I", img, 24)[0]
    header, dtb = struct.unpack_from("<II", img, 2096)
    table = struct.unpack_from("<I", img, 2112)[0]
    size = struct.unpack_from("<I", img, 2124)[0]
    pad = lambda n: (n + page - 1) // page * page
    start = pad(header) + pad(ramdisk) + pad(dtb) + pad(table)
    old = bytes(img[start:start + size])
    new = b"".join(l for l in old.splitlines(True)
                   if l.split(b"=")[0].strip() != KEY.encode())
    img[start:start + size] = new + bytes(size - len(new))
    struct.pack_into("<I", img, 2124, len(new))
    return bytes(img)

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] == sys.argv[2]:
        sys.exit("usage: strip_bootconfig.py INPUT OUTPUT (must differ)")
    with open(sys.argv[1], "rb") as f:
        out = strip(f.read())
    with open(sys.argv[2], "xb") as f:
        f.write(out)
