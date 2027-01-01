import struct, sys
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from trim_dt import trim_vendor_boot, trim_dtbo, trim_boot, pad, match
import struct as _s
_h = bytearray(4096); _h[:8] = b"ANDROID!"; _s.pack_into("<II", _h, 8, 5000, 100); _s.pack_into("<I", _h, 40, 4)
_b = bytes(_h) + b"k" * 8192 + b"r" * 100 + bytes(1 << 20)
_t = trim_boot(_b)
assert len(_t) == 4096 + 8192 + 4096 and _t[4096:12388] == _b[4096:12388] and trim_boot(_t) == _t
for _bad in (_b[:12300], b"junk" * 2000):
    try:
        trim_boot(_bad)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted a bad boot.img")
from collect_dt import base_dtb, overlay

def tree(n, fill):
    return struct.pack(">II", 0xd00dfeed, n) + bytes([fill]) * (n - 8)

dtbs = b"".join(tree(3001 + i, i) for i in range(11))
vrd, table, bc = b"v" * 5000, b"t" * 216, b"bootconfig=1\n"
h = bytearray(4096)
h[:8] = b"VNDRBOOT"
struct.pack_into("<II", h, 8, 4, 4096)
struct.pack_into("<I", h, 24, len(vrd))
struct.pack_into("<II", h, 2096, 2128, len(dtbs))
struct.pack_into("<4I", h, 2112, len(table), 2, 108, len(bc))
full = bytes(h) + b"".join(x.ljust(pad(len(x)), b"\0") for x in (vrd, dtbs, table, bc)) + b"AVBf" * 64
out = trim_vendor_boot(full, 8)
assert struct.unpack_from("<I", out, 2100)[0] == 3009
assert out[:2100] == full[:2100] and out[2104:4096] == full[2104:4096]
assert out[4096:4096 + 8192] == full[4096:4096 + 8192]         # ramdisks, with dlkm
assert out[12288:16384] == tree(3009, 8).ljust(4096, b"\0")
assert out[16384:20480] == table.ljust(4096, b"\0")
assert out[20480:] == bc.ljust(4096, b"\0")
assert base_dtb(out) == base_dtb(full) == tree(3009, 8)

ov = [tree(100 + i, i) for i in range(30)]
t = bytearray(struct.pack(">8I", 0xd7b7ab1e, 0, 32, 32, 30, 32, 4096, 0) + bytes(30 * 32))
for i, d in enumerate(ov):
    struct.pack_into(">8I", t, 32 + 32 * i, len(d), len(t), i, 7, 1 << 8, 2, 3, 4)
    t += d
small = trim_dtbo(bytes(t), 27)
assert len(small) == 4096 and overlay(small) == overlay(bytes(t)) == ov[27]
assert struct.unpack_from(">6I", small, 40) == (27, 7, 1 << 8, 2, 3, 4)   # id, rev, custom

for fn, good in ((trim_vendor_boot, full), (trim_dtbo, bytes(t))):
    for bad in (b"", good[:100], good[:len(good) // 2], b"x" * 9000, out if fn is trim_vendor_boot else small):
        try:
            fn(bad, 8 if fn is trim_vendor_boot else 27)
            raise AssertionError("accepted bad input")
        except (ValueError, struct.error):
            pass
for cut in range(0, len(full) - 300, 997):
    try:
        assert trim_vendor_boot(full[:cut], 8) == out     # only padding may be missing
    except (ValueError, struct.error):
        pass

def board(msm, sub, model):
    names = b"qcom,msm-id\0qcom,board-id\0model\0"
    body = struct.pack(">II", 1, 0)
    for off, val in ((0, struct.pack(">2I", msm, 0x10000)), (12, struct.pack(">2I", 0, sub)),
                     (26, model + b"\0")):
        body += struct.pack(">III", 3, len(val), off) + val + bytes(-len(val) % 4)
    body += struct.pack(">II", 2, 9)
    head = struct.pack(">10I", 0xd00dfeed, 56 + len(body) + len(names), 56, 56 + len(body),
                       40, 17, 16, 0, len(names), len(body))
    return head + bytes(16) + body + names

ref = board(568, 0x600, b"Sky 4GB")
other = [board(568, 0, b"Sky"), board(568, 0x600, b"QRD"), ref, board(7, 0x600, b"Sky 4GB")]
assert match(other, ref, "x") == 2                   # by board, whatever the order
assert match(other + [ref], ref, "x") == 2           # exact copies are one entry
for trees in (other[:2], other + [ref + b"\0"]):     # none, or two that differ
    try:
        match(trees, ref, "x")
        raise AssertionError("picked one")
    except ValueError:
        pass
print("trim: ok")
