#!/usr/bin/env python3
"""Remove the loader from a dump of a boot slot: unloader.py [SLOT STOCK OUT]
(default ~/slot.img ~/boot.img ~/boot_now.img). STOCK is an unpatched boot.img with the same kernel: the loader
does not keep the original kernel header. SLOT's ramdisk (and so root) is kept. Writes OUT only."""
import os, struct, sys

def pad(n):
    return (n + 4095) // 4096 * 4096

def remove(slot, stock):
    for d, what in ((slot, "slot"), (stock, "stock image")):
        if len(d) < 4096 or d[:8] != b"ANDROID!" or struct.unpack_from("<I", d, 40)[0] != 4:
            raise ValueError("the %s is not a v4 boot image" % what)
    if b"SKY LOADER" not in slot:
        raise ValueError("the slot has no loader")
    if b"SKY LOADER" in stock:
        raise ValueError("the stock image has the loader too")
    k = struct.unpack_from("<I", stock, 8)[0]
    sk, r = struct.unpack_from("<II", slot, 8)
    sig = struct.unpack_from("<I", slot, 1580)[0]
    # the loader changes only the first 64 kernel bytes and appends
    if not (64 < k <= sk and len(stock) >= 4096 + k and slot[4160:4096 + k] == stock[4160:4096 + k]):
        raise ValueError("kernels differ")
    a = 4096 + pad(sk)
    b = a + pad(r)
    end = b + pad(sig)
    if end > len(slot):
        raise ValueError("the slot dump is cut short")
    head = bytearray(slot[:4096])
    struct.pack_into("<I", head, 8, k)
    new = b"".join([bytes(head)] + [p + bytes(pad(len(p)) - len(p))
                   for p in (stock[4096:4096 + k], slot[a:a + r], slot[b:b + sig])])
    new += bytes(max(0, end - len(new)))
    new += slot[len(new):]
    if len(new) != len(slot) or b"SKY LOADER" in new:
        raise ValueError("the loader is still there")
    return new

if __name__ == "__main__":
    h = os.path.expanduser("~")
    args = sys.argv[1:] or [h + "/slot.img", h + "/boot.img", h + "/boot_now.img"]
    if len(args) != 3:
        sys.exit(__doc__)
    try:
        with open(args[0], "rb") as f:
            slot = f.read()
        with open(args[1], "rb") as f:
            stock = f.read()
        out = remove(slot, stock)
        with open(args[2], "xb") as f:
            f.write(out)
    except (ValueError, OSError, struct.error) as e:
        sys.exit("STOP: %s" % e)
    print("OK: wrote " + args[2])
