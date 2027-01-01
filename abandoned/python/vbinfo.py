#!/usr/bin/env python3
"""Show a vendor_boot v3/v4 header and the device trees in it. Read only."""
import struct, sys

def info(d):
    if d[:8] != b"VNDRBOOT":
        return ["not a vendor_boot image"]
    u = lambda o: struct.unpack_from("<I", d, o)[0]
    ver, page, rd, hsize, dsize = u(8), u(12), u(24), u(2096), u(2100)
    out = [f"version {ver} page {page} header {hsize} ramdisk {rd:#x} dtb {dsize:#x}"]
    if not page:
        return out
    pad = lambda n: (n + page - 1) // page * page
    at = pad(hsize) + pad(rd)
    out.append(f"dtb section at {at:#x}, first bytes {d[at:at + 16].hex()}")
    off, n = at, 0
    while off + 8 <= min(at + dsize, len(d)):
        magic, size = struct.unpack_from(">II", d, off)
        if magic != 0xd00dfeed or size < 40 or off + size > at + dsize:
            out.append(f"stopped at {off:#x}: word {magic:#010x} size {size:#x}")
            break
        off, n = off + size, n + 1
    out.append(f"device trees: {n}")
    found = d.find(b"\xd0\x0d\xfe\xed")
    out.append(f"first device tree magic in file: {found:#x}" if found >= 0 else "no device tree magic in file")
    return out

if __name__ == "__main__":
    with open(sys.argv[1], "rb") as f:
        print("\n".join(info(f.read())))
