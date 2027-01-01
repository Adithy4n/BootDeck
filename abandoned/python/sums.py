#!/usr/bin/env python3
"""Print the sum_ lines for a boot.cfg entry: python sums.py boot.img vendor_boot.img >> boot.cfg"""
import array, struct, sys

def sum32(data):
    h = 0
    for w in array.array("I", data + bytes(-len(data) % 4)):
        h = (h * 31 + w) & 0xffffffff
    return h

def parts(boot, vendor):
    u = lambda d, o: struct.unpack_from("<I", d, o)[0]
    pad = lambda n: (n + 4095) // 4096 * 4096
    assert boot[:8] == b"ANDROID!" and vendor[:8] == b"VNDRBOOT" and u(vendor, 12) == 4096
    ksize, rsize = u(boot, 8), u(boot, 12)
    voff = pad(u(vendor, 2096))
    return (("sum_kernel", boot[4096:4096 + ksize]),
            ("sum_vramdisk", vendor[voff:voff + u(vendor, 24)]),
            ("sum_ramdisk", boot[4096 + pad(ksize):4096 + pad(ksize) + rsize]))

if __name__ == "__main__":
    b, v = (open(f, "rb").read() for f in sys.argv[1:3])
    for name, data in parts(b, v):
        print("  %-12s %08X" % (name, sum32(data)))
