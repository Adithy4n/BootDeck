#!/usr/bin/env python3
"""Fake cust (real ext4 from mke2fs), device tree and bootconfig for test_stub.c."""
import os, struct, subprocess, sys

out = sys.argv[1]
tree = os.path.join(out, "tree")
os.makedirs(tree + "/multiboot", exist_ok=True)
os.makedirs(tree + "/roms/test1", exist_ok=True)
os.makedirs(tree + "/Fox", exist_ok=True)

def write(name, data):
    with open(os.path.join(tree, name), "wb") as f:
        f.write(data)

# device tree
names = bytearray()
def prop(name, value):
    off = len(names)
    names.extend(name.encode() + b"\0")
    return struct.pack(">III", 3, len(value), off) + value + bytes(-len(value) % 4)
def node(name, *body):
    n = name.encode() + b"\0"
    return struct.pack(">I", 1) + n + bytes(-len(n) % 4) + b"".join(body) + struct.pack(">I", 2)

def fdt(body):
    s = body + struct.pack(">I", 9)
    h = struct.pack(">10I", 0xd00dfeed, 56 + len(s) + len(names), 56, 56 + len(s), 40, 17, 16, 0,
                    len(names), len(s))
    return h + bytes(16) + s + names
def own(mark=True, hyp=True):
    res = [node("hyp@c0000000", prop("reg", struct.pack(">4I", 0, 0xc0000000, 0, 0x200000)))] if hyp else []
    return fdt(node("", *([prop("sky,prepared", b"")] if mark else []), prop("model", b"ROM\0"),
                    node("chosen"), node("reserved-memory", *res)))
def total(d):
    h = 0
    for (w,) in struct.iter_unpack("<I", d + bytes(-len(d) % 4)):
        h = (h * 31 + w) & 0xffffffff
    return h
DROP = b"a main.only=1\nk androidboot.main_only\n"
def line(d):
    return b"  dtb /roms/test1/rom.dtb\n  sum_dtb %08X\n" % total(d)
DL = b"  drop /roms/test1/main.drop\n  sum_drop %08X\n" % total(DROP)
D = b"  dtb /roms/test1/rom.dtb\n"
FULL = own()
BASE = open("config/boot.cfg", "rb").read() + line(FULL) + DL
write("roms/test1/rom.dtb", FULL)
write("roms/test1/main.drop", DROP)
write("multiboot/boot.cfg", BASE)

boot = bytearray(os.urandom(4 << 20))
K = 0x234000  # longer than image_size (0x200000), as on sky
boot[:8] = b"ANDROID!"
struct.pack_into("<II", boot, 8, K, 0x1000)
struct.pack_into("<I", boot, 40, 4)
struct.pack_into("<I", boot, 4096 + 4, 0x14000800)
boot[4096 + 56:4096 + 60] = b"ARMd"
boot[44:44 + 1536] = b"boot.own=1".ljust(1536, b"\0")
struct.pack_into("<QQQ", boot, 4096 + 8, 0, 0x200000, 0xa)
write("roms/test1/boot.img", boot)
# Packed with no padding, odd sizes as on sky; the second header straddles a block.
def tree_of(total, mark):
    """A small real tree with qcom,msm-id and qcom,board-id, padded to total bytes."""
    names = b"qcom,msm-id\0qcom,board-id\0"
    body = struct.pack(">II", 1, 0)
    body += struct.pack(">III2I", 3, 8, 0, mark, 0x10000)
    body += struct.pack(">III2I", 3, 8, 12, mark + 1, 0)
    body += struct.pack(">II", 2, 9)
    head = struct.pack(">10I", 0xd00dfeed, total, 56, 56 + len(body), 40, 17, 16, 0, len(names), len(body))
    return (head + bytes(16) + body + names).ljust(total, b"\0")

dtbs = b"".join(tree_of(n, 0x100 + i) for i, n in enumerate([4094] + [3003] * 11))
overlay = tree_of(501, 0x200)
open(out + "/want.dtb", "wb").write(tree_of(3003, 0x108))
open(out + "/want.dtbo", "wb").write(overlay)
vb = bytearray(4096) + bytes(8192) + dtbs
vb[:8] = b"VNDRBOOT"
struct.pack_into("<II", vb, 8, 4, 4096)
struct.pack_into("<I", vb, 24, 5000)
struct.pack_into("<II", vb, 2096, 2128, len(dtbs))
vrd = os.urandom(5000)
vb[4096:4096 + 5000] = vrd
ROM_ARGS = b"rom.only=1 console=ttyMSM0"
ROM_BC = b'androidboot.hardware=qcom\nandroidboot.slot_suffix=_rom\nandroidboot.init_fatal_reboot_target=recovery\n'
vb[28:28 + len(ROM_ARGS)] = ROM_ARGS
struct.pack_into("<I", vb, 2124, len(ROM_BC))
vb += bytes(-len(vb) % 4096) + ROM_BC.ljust(4096, b"\0")
write("roms/test1/vendor_boot.img", vb)
grd = bytes(boot[4096 + K:4096 + K + 0x1000])
open(out + "/kernel.bin", "wb").write(boot[4096:4096 + K])
open(out + "/ramdisks.bin", "wb").write(vrd + grd)
dtbo = bytearray(8192)
struct.pack_into(">8I", dtbo, 0, 0xd7b7ab1e, 8192, 32, 32, 30, 32, 4096, 0)
struct.pack_into(">II", dtbo, 32 + 27 * 32, len(overlay), 1001)
dtbo[1001:1001 + len(overlay)] = overlay
write("roms/test1/dtbo.img", dtbo)
open(out + "/boot.sum", "w").write(str(sum(struct.unpack("<262144I", boot[:1 << 20])) & 0xffffffff))

img = out + "/cust.img"
if os.path.exists(img):
    os.remove(img)
subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-d", tree, img, "64M"], check=True)

# direct mode with the right sums, then with a wrong one
lines = subprocess.run([os.environ["SKYTOOL"], "sums", tree + "/roms/test1/boot.img",
                        tree + "/roms/test1/vendor_boot.img"], check=True, capture_output=True).stdout
direct = BASE.replace(b"menu ask", b"menu direct").replace(
    b"default main", b"default rom")
for name, extra in (("direct", lines), ("badsum", lines.replace(b"sum_kernel ", b"sum_kernel 1", 1)[:])):
    if name == "badsum":
        first = lines.split(b"\n")[0].split()[1]
        extra = lines.replace(first, b"%08X" % (int(first, 16) ^ 1))
    write("multiboot/boot.cfg", direct + extra)
    if os.path.exists(out + "/cust_" + name + ".img"):
        os.remove(out + "/cust_" + name + ".img")
    subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-d", tree, out + "/cust_" + name + ".img", "64M"], check=True)

INITRD = 0xa0000000
params = (b'androidboot.slot_suffix = "_a"\nandroidboot.dtb_idx = "8"\n'
          b'androidboot.dtbo_idx = "27"\n')
params += b"androidboot.main_only=1\n"
params += b"androidboot.init_fatal_reboot_target=recovery\n"
rd = vrd + grd + params
rd += struct.pack("<II", len(params), sum(params)) + b"#BOOTCONFIG\n"
struct_ = node("", prop("model", b"Test Sky\0"),
    node("chosen", prop("bootargs", b"abl.args=1 main.only=1\0"),
                   prop("linux,initrd-start", struct.pack(">Q", INITRD)),
                   prop("linux,initrd-end", struct.pack(">Q", INITRD + len(rd)))),
    node("memory@80000000", prop("reg", struct.pack(">4I", 0, 0x80000000, 0, 0x60000000))),
    node("reserved-memory",
         node("sky_splash_region", prop("reg", struct.pack(">4I", 0, 0xb8000000, 0, 0x2b00000))),
         node("hyp@c0000000", prop("reg", struct.pack(">4I", 0, 0xc0000000, 0, 0x200000)),
                              prop("no-map", b"")))
    ) + struct.pack(">I", 9)
so, st = 56, 56 + len(struct_)
head = struct.pack(">10I", 0xd00dfeed, st + len(names), so, st, 40, 17, 16, 0, len(names), len(struct_))
head += bytes(16)          # empty reserve map at offset 40
open(out + "/dtb.bin", "wb").write(head + struct_ + names)
open(out + "/initrd.bin", "wb").write(rd)
write("multiboot/boot.cfg", BASE)   # leave the tree as cust.img has it

# entries with their own tree
cfg = open("config/boot.cfg", "rb").read().replace(b"menu ask", b"menu direct").replace(
    b"default main", b"default rom")
# each tree is built once: its checksum must be of the bytes that are written
full_tree, raw_tree, nores_tree, junk = FULL, own(mark=False), own(hyp=False), b"\xff" * 500
# a header whose string block lies outside the tree, with a sum that matches
odd = bytearray(full_tree); struct.pack_into(">I", odd, 12, 0x7ffffff0); odd = bytes(odd)
for name, extra, tree_bytes in (
        ("own", line(full_tree) + DL, full_tree),
        ("own_missing", b"  dtb /roms/test1/none.dtb\n  sum_dtb 0\n" + DL, full_tree),
        ("own_raw", line(raw_tree) + DL, raw_tree),
        ("own_nores", line(nores_tree) + DL, nores_tree),
        ("own_junk", line(junk) + DL, junk),
        ("own_odd", line(odd) + DL, odd),
        ("own_nosum", D + DL, full_tree),
        ("own_badsum", D + b"  sum_dtb 1\n" + DL, full_tree),
        ("nodtb", b"", full_tree),
        ("nodrop", line(full_tree), full_tree),
        ("baddrop", line(full_tree) + DL.split(b"  sum_drop")[0] + b"  sum_drop 1\n", full_tree)):
    write("multiboot/boot.cfg", cfg + extra)
    write("roms/test1/rom.dtb", tree_bytes)
    if os.path.exists(out + "/cust_" + name + ".img"):
        os.remove(out + "/cust_" + name + ".img")
    subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-d", tree, out + "/cust_" + name + ".img", "64M"], check=True)
write("roms/test1/rom.dtb", full_tree)
write("multiboot/boot.cfg", BASE)
