"""Refuse a test boot.img without the patched init or without ro.gsid.image_running=1."""
import struct, sys
from patch_ramdisk import has_prop, lz4_unpack

def patched(img):
    if img[:8] != b"ANDROID!" or struct.unpack_from("<I", img, 40)[0] != 4:
        return False
    ksize, rsize = struct.unpack_from("<II", img, 8)
    start = 4096 + (ksize + 4095) // 4096 * 4096
    cpio = lz4_unpack(img[start:start + rsize])
    return b"sky: device setup failed" in cpio and has_prop(cpio)

if __name__ == "__main__":
    with open(sys.argv[1], "rb") as f:
        if not patched(f.read()):
            sys.exit("STOP: boot.img lacks the patched init or ro.gsid.image_running=1")
