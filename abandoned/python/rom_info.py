#!/usr/bin/env python3
"""Read Android version and patch level from a test boot.img (header v3/v4)."""
import struct, sys

def info(data):
    if data[:8] != b"ANDROID!" or struct.unpack_from("<I", data, 40)[0] < 3:
        raise ValueError("not a v3/v4 boot image")
    v = struct.unpack_from("<I", data, 16)[0]
    major, patch = v >> 25, v & 0x7ff
    if not major or not patch:
        raise ValueError("version not set in header; read it from the ROM's build.prop")
    return major, f"{2000 + (patch >> 4)}-{patch & 15:02d}"

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: rom_info.py boot.img")
    with open(sys.argv[1], "rb") as f:
        major, patch = info(f.read(4096))
    print(f"android={major}\npatch={patch}\ninit=prebuilt/init/android-{major}/init")
