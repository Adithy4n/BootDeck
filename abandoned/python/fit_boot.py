#!/usr/bin/env python3
"""Make a stock boot.img fit its slot so the loader can be added: fit_boot.py IN OUT PARTITION_BYTES
Pads a smaller image, keeps the AVB footer at the end, and if vbmeta sits where the loader grows,
moves it 1 MiB further on and updates the footer. Writes files only."""
import struct, sys

GAP = 1 << 20       # far more than the loader adds

def fit(img, n):
    pad = lambda x: (x + 4095) // 4096 * 4096
    if img[:8] != b"ANDROID!" or len(img) < 4096 or struct.unpack_from("<I", img, 40)[0] != 4:
        raise ValueError("not a v4 boot image")
    if len(img) > n:
        raise ValueError("image is larger than the partition")
    d = bytearray(img)
    foot = bytes(d[-64:])
    if foot[:4] != b"AVBf":
        return bytes(d) + bytes(n - len(d))
    off, size = struct.unpack_from(">QQ", foot, 20)
    k, r = struct.unpack_from("<II", d, 8)
    end = 4096 + pad(k) + pad(r) + pad(struct.unpack_from("<I", d, 1580)[0])
    if not (end <= off and off + size <= len(d) - 64 and d[off:off + 4] == b"AVB0"):
        raise ValueError("unexpected AVB layout")
    d[-64:] = bytes(64)
    d += bytes(n - len(d))
    if off < end + GAP:
        new = pad(off + size) + GAP
        if new + size > n - 64:
            raise ValueError("no room to move vbmeta")
        blob = bytes(d[off:off + size])
        d[off:off + size] = bytes(size)
        d[new:new + size] = blob
        off = new
    f = bytearray(foot)
    struct.pack_into(">Q", f, 20, off)
    d[-64:] = f
    return bytes(d)

if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] == sys.argv[2]:
        sys.exit("usage: fit_boot.py IN OUT PARTITION_BYTES")
    try:
        with open(sys.argv[1], "rb") as f:
            out = fit(f.read(), int(sys.argv[3]))
        with open(sys.argv[2], "xb") as f:
            f.write(out)
    except (ValueError, OSError, struct.error) as e:
        sys.exit("STOP: %s" % e)
