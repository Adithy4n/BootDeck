#!/usr/bin/env python3
"""tools/rom_dtb.py with small fake images; builds merge_dt and cfg.c with cc. No phone."""
import gzip, os, struct, subprocess, sys, tempfile, zipfile

sys.dont_write_bytecode = True
sys.path[:0] = ["abandoned/python"]
import rom_dtb as r
import kernel_flash as k
import prepare_dtb
from sums import sum32
from patch_ramdisk import lz4_pack

def dtb(tree):
    """tree: (name, {prop: bytes}, [children])"""
    names = bytearray()
    def node(name, props, kids):
        n = name.encode() + b"\0"
        out = struct.pack(">I", 1) + n + bytes(-len(n) % 4)
        for key, v in props.items():
            out += struct.pack(">III", 3, len(v), len(names)) + v + bytes(-len(v) % 4)
            names.extend(key.encode() + b"\0")
        return out + b"".join(node(*c) for c in kids) + struct.pack(">I", 2)
    body = node(*tree) + struct.pack(">I", 9)
    total = 56 + len(body) + len(names)
    return struct.pack(">10I", 0xd00dfeed, total, 56, 56 + len(body), 40, 17, 16, 0,
                       len(names), len(body)) + bytes(16) + body + bytes(names)

def be(*v):
    return struct.pack(">%dI" % len(v), *v)

def ids(board, model=b"Sky\0"):
    return {"qcom,msm-id": be(0x238, 0x10000), "qcom,board-id": be(*board), "model": model}

def base(board, mark=b"x", model=b"Sky\0", reserve=True):
    kids = [("soc", {"phandle": be(1), "mark": mark}, []), ("chosen", {"bootargs": b"a\0"}, []),
            ("__symbols__", {"soc": b"/soc\0"}, [])]
    if reserve:
        kids.append(("reserved-memory", {}, [("fw", {"reg": be(0, 0x80000000, 0, 0x100000), "no-map": b""}, [])]))
    return dtb(("", ids(board, model), kids))

def over(board, mark=b"yes\0"):
    return dtb(("", ids(board), [("fragment@0", {"target": be(0xffffffff)}, [("__overlay__", {"added": mark}, [])]),
                                 ("__fixups__", {"soc": b"/fragment@0:target:0\0"}, [])]))

def vendor(dtbs):
    h = bytearray(4096)
    h[:8] = b"VNDRBOOT"
    struct.pack_into("<II", h, 8, 4, 4096)
    data = b"".join(dtbs)
    struct.pack_into("<II", h, 2096, 2128, len(data))
    return bytes(h) + data.ljust((len(data) + 4095) // 4096 * 4096, b"\0")

def dtbo(overs):
    table = 32 + 32 * len(overs)
    head = be(0xd7b7ab1e, table + sum(map(len, overs)), 32, 32, len(overs), 32, 4096, 0)
    entries, at = b"", table
    for d in overs:
        entries += be(len(d), at, 0, 0, 0, 0, 0, 0)
        at += len(d)
    return head + entries + b"".join(overs)

def kernel(version):
    h = bytearray(64)
    struct.pack_into("<QQ", h, 8, 0, 0x20000)
    h[56:60] = b"ARM\x64"
    return bytes(h) + b"Linux version %s (x)\0" % version

def boot(kern):
    h = bytearray(4096)
    h[:8] = b"ANDROID!"
    struct.pack_into("<II", h, 8, len(kern), 0)
    struct.pack_into("<I", h, 40, 4)
    return bytes(h) + k.padded(kern)

def stops(text, f, *a):
    try:
        f(*a)
    except ValueError as e:
        assert text in str(e), e
        return
    raise AssertionError("accepted: " + text)

A, B = (0x1000b, 0), (0x1000b, 0x600)
# the main ROM: ABL used DTB 1 and overlay 0; the test ROM orders them the other way
REF_VB, REF_BO = vendor([base(A), base(B)]), dtbo([over(B), over(A)])
ROM_VB, ROM_BO = vendor([base(B, b"rom-B"), base(A, b"rom-A")]), dtbo([over(A, b"rom-oA\0"), over(B, b"rom-oB\0")])
BC = 'androidboot.dtb_idx = "1"\nandroidboot.dtbo_idx = "0"\n'

n, m, d, o = r.pick(ROM_VB, ROM_BO, REF_VB, REF_BO, BC)
assert (n, m) == (0, 1) and b"rom-B" in d and b"rom-oB" in o
assert r.pick(ROM_VB, ROM_BO, None, None, "", (1, 0))[:2] == (1, 0)
# another model name still matches by msm-id and board-id
assert r.pick(vendor([base(B, model=b"Other\0")]), ROM_BO, REF_VB, REF_BO, BC)[0] == 0
stops("no entry has", r.pick, vendor([base(A)]), ROM_BO, REF_VB, REF_BO, BC)
stops("all fit", r.pick, vendor([base(B, b"1"), base(B, b"2")]), ROM_BO, REF_VB, REF_BO, BC)
stops("no usable", r.pick, ROM_VB, ROM_BO, REF_VB, REF_BO, "")
stops("no usable", r.pick, ROM_VB, ROM_BO, REF_VB, REF_BO, BC.replace('"1"', '"9"'))
stops("rom.conf", r.pick, ROM_VB, ROM_BO, None, None, "", (5, 0))
stops("truncated", r.pick, ROM_VB[:4100], ROM_BO, REF_VB, REF_BO, BC)
stops("dtbo", r.pick, ROM_VB, b"junk" * 20, REF_VB, REF_BO, BC)

# msm-id lists differ between ROMs: the main DTB's chip and the board-id (RAM variant) decide
def multi(msms, board, mark):
    return dtb(("", {"qcom,msm-id": be(*[v for m in msms for v in (m, 0x10000)]), "qcom,board-id": be(*board)},
                [("m", {"mark": mark}, [])]))
vb = vendor([multi([m], (0, v), b"%x-%x" % (m, v)) for v in (0x600, 0) for m in (0x238, 0x25a)])
ref_bo = dtbo([multi([0x25a, 0x238], (0x1000b, 0x600), b"r4"), multi([0x25a, 0x245, 0x238], (0x1000b, 0), b"r")])
rom_bo = dtbo([multi([m], (0x1000b, v), b"%x-%x" % (m, v)) for v in (0x600, 0) for m in (0x25a, 0x238)])
for dtb_i, bo_i, want in ((2, 1, (2, 3)), (0, 0, (0, 1)), (3, 1, (3, 2)), (1, 0, (1, 0))):
    bc = "androidboot.dtb_idx=%d\nandroidboot.dtbo_idx=%d\n" % (dtb_i, bo_i)
    assert r.pick(vb, rom_bo, vb, ref_bo, bc)[:2] == want, (dtb_i, bo_i)

assert r.conf("# c\ndtb 1\ndtbo 2\ntimeout 0\ndefault rom\n")["dtbo"] == 2
for text in ("tree abl", "dtb 1", "timeout 1000", "menu", "color red", "dtb -1\ndtbo 1",
             "menu ask\nmenu ask"):
    stops("rom.conf", r.conf, text)

cfg = open("config/boot.cfg").read()
with_tree = r.set_tree(cfg, r.tree_lines(b"tree", b"drop", (1, 2)))
assert r.uses_tree(with_tree) and not r.uses_tree(cfg) and r.by_hand_in(with_tree) == (1, 2)
assert "sum_dtb %08X" % sum32(b"tree") in with_tree and "sum_drop %08X" % sum32(b"drop") in with_tree
assert r.set_tree(with_tree, "") == cfg

# the main ROM's words and keys, listed so that the loader removes them
def main_boot(cmdline=b"main.boot=1"):
    h = bytearray(4096)
    h[:8] = b"ANDROID!"
    h[44:44 + len(cmdline)] = cmdline
    return bytes(h)
def with_extras(v, cmdline, bootconfig):
    v = bytearray(v) + bytes(-len(v) % 4096) + bootconfig
    v[28:28 + len(cmdline)] = cmdline
    struct.pack_into("<I", v, 2124, len(bootconfig))
    return bytes(v)
MAIN_VB = with_extras(REF_VB, b'main.ven=2 q="a b"', b"androidboot.main_only=1\nandroidboot.hardware=qcom\n")
listed = r.main_drop(main_boot(), MAIN_VB, BC).decode().splitlines()
for line in ("a main.boot=1", "a main.ven=2", 'a q="a b"', "k androidboot.main_only", "k androidboot.hardware"):
    assert line in listed, (line, listed)
stops("main ROM's boot", r.main_drop, b"junk" * 2000, MAIN_VB, BC)
stops("no usable", r.main_drop, main_boot(), MAIN_VB, "")
later = r.set_tree(cfg + "entry z\n  type slot\n", "  dtb /x\n")
assert later.index("dtb /x\n") < later.index("entry z")
stops("entry rom", r.set_tree, "entry main\n", "")
assert r.set_global(cfg, "timeout", 9).count("timeout 9\n") == 1
with tempfile.TemporaryDirectory() as t:
    merge_dt = prepare_dtb.build(t)
    path = lambda *p: os.path.join(t, *p)
    abl = dtb(("", ids(B), [("chosen", {"bootargs": b"abl\0"}, []), ("memory", {"device_type": b"memory\0"}, []),
                            ("reserved-memory", {}, [("fw", {"reg": be(0, 0x80000000, 0, 0x100000),
                                                             "no-map": b""}, [])])]))
    for name, data in (("abl.dtb", abl), ("ref_vb", MAIN_VB), ("ref_boot", main_boot()), ("ref_bo", REF_BO), ("bc", BC.encode())):
        r.write(path(name), data)

    def run(*args):
        return subprocess.run([os.environ["SKYTOOL"], "rom-dtb", *args, "--ref-boot", path("ref_boot"),
                               "--ref-vendor-boot", path("ref_vb"),
                               "--ref-dtbo", path("ref_bo"), "--bootconfig", path("bc"), "--fdt", path("abl.dtb")], capture_output=True, text=True)

    def fresh(vb=ROM_VB, kern=kernel(b"6.6.166"), **files):
        for d in ("pre", "in"):
            os.makedirs(path(d), exist_ok=True)
            for f in os.listdir(path(d)):
                os.remove(path(d, f))
        for name, data in (("boot.img", boot(kern)), ("vendor_boot.img", vb), ("dtbo.img", ROM_BO)):
            r.write(path("pre", name), data)
        for name, data in files.items():
            r.write(path("in", name.replace("_img", ".img").replace("_conf", ".conf")), data)

    def prepare():
        return run("prepare", path("pre"), path("in"), merge_dt)

    fresh()
    p = prepare()
    assert p.returncode == 0 and "DTB 0 and overlay 1" in p.stdout, p
    tree = r.read(path("pre", "rom.dtb"))
    assert b"rom-B" in tree and b"rom-oB" in tree and b"sky,prepared" in tree
    small_vb, small_bo = r.read(path("pre", "vendor_boot.img")), r.read(path("pre", "dtbo.img"))
    assert len(r.dtb_list(small_vb)[1]) == 1 and len(r.overlay_list(small_bo)) == 1
    assert b"rom-B" in small_vb and b"rom-A" not in small_vb and b"rom-oA" not in small_bo
    # trimmed images can be picked from again, also with indexes chosen by hand on the full ones
    assert r.pick(small_vb, small_bo, REF_VB, REF_BO, BC)[:2] == (0, 0)
    assert r.pick(small_vb, small_bo, None, None, "", (1, 1))[:2] == (0, 0)
    r.write(path("boot.cfg"), open("config/boot.cfg", "rb").read())
    assert run("cfg", path("boot.cfg"), path("pre")).returncode == 0
    made = r.read(path("boot.cfg")).decode()
    drop = r.read(path("pre", "main.drop"))
    assert "sum_dtb %08X" % sum32(tree) in made and "sum_drop %08X" % sum32(drop) in made
    assert b"main_only" in drop
    # the loader's own parser must take it
    r.write(path("p.c"), b'#include <stdio.h>\n#include <string.h>\n#include "cfg.h"\n'
            b'int main(void){static char b[8192];struct cfg c;size_t n=fread(b,1,sizeof b,stdin);'
            b'return !(!cfg_parse(b,n,&c)&&c.e[1].has_sum_dtb&&c.e[1].has_sum_drop'
            b'&&!strcmp(c.e[1].dtb,"/roms/test1/rom.dtb"));}\n')
    subprocess.run(["cc", "-Iloader", path("p.c"), "loader/cfg.c", "-o", path("parse")], check=True)
    subprocess.run([path("parse")], input=made.encode(), check=True)

    fresh(kern=gzip.compress(kernel(b"5.10.9")))            # unpacked, same line
    p = prepare()
    assert p.returncode == 0 and "unpacked" in p.stdout, p
    assert kernel(b"5.10.9") in r.read(path("pre", "boot.img"))
    fresh(rom_conf=b"timeout 9\ndefault rom\n")
    assert prepare().returncode == 0
    r.write(path("boot.cfg"), made.encode())
    assert run("cfg", path("boot.cfg"), path("pre")).returncode == 0
    out = r.read(path("boot.cfg")).decode()
    assert r.uses_tree(out) and "timeout 9\n" in out and "default rom\n" in out
    fresh(rom_conf=b"tree abl\n")                           # the main ROM's tree is no longer a choice
    assert prepare().returncode
    fresh(vb=vendor([base(A)]), vendor_boot_img=ROM_VB)     # the folder's own image wins
    p = prepare()
    assert p.returncode == 0 and "the one in the folder" in p.stdout, p
    for files, text in (({"dtbo_img": b"junk"}, "not a dtbo.img"), ({"rom_conf": b"nonsense"}, "rom.conf"),
                        ({"vendor_boot_img": vendor([base(A)])}, "no entry has"),
                        ({"vendor_boot_img": vendor([base(B, reserve=False)])}, "does not reserve firmware memory")):
        fresh(**files)
        p = prepare()
        assert p.returncode and "STOP" in p.stderr and text in p.stderr, (text, p)
    fresh(vb=ROM_VB[:4100])
    assert prepare().returncode

    # firmware memory the ROM's tree misses is reserved for it
    wide = dtb(("", ids(B), [("chosen", {"bootargs": b"abl\0"}, []), ("memory", {"device_type": b"memory\0"}, []), ("reserved-memory", {}, [("fw", {"reg": be(0, 0x80000000, 0, 0x300000),
                                                              "no-map": b""}, [])])]))
    r.write(path("abl.dtb"), wide)
    fresh()
    p = prepare()
    assert p.returncode == 0 and "0x80100000-0x80300000" in p.stdout, p
    r.write(path("abl.dtb"), abl)

    # a kernel zip on a ROM with its own tree: rom.dtb and its sum follow the new images
    FSTAB = b"system /system erofs ro wait\n"
    def full_vendor(tree_bytes):
        h = bytearray(vendor([tree_bytes])[:4096])
        entry = bytearray(108)
        struct.pack_into("<I", entry, 8, 3)
        struct.pack_into("<III", h, 2112, 108, 1, 108)
        return k.vendor_write(h, [[entry, lz4_pack(FSTAB)]], tree_bytes, b"")
    init = b"sky: device setup failed"
    head = b"070701" + b"".join(b"%08X" % v for v in [0, 0o100644, 0, 0, 0, 0, len(init), 0, 0, 0, 0, 5, 0])
    cpio = head + b"init\0" + bytes(1) + init
    cpio += bytes(-len(cpio) % 4)
    name, prop = b"system/etc/ramdisk/build.prop\0", b"ro.gsid.image_running=1\npersist.sys.disable_rescue=true\n"
    head = b"070701" + b"".join(b"%08X" % v for v in [0, 0o100644, 0, 0, 0, 0, len(prop), 0, 0, 0, 0, len(name), 0])
    cpio += head + name + bytes(-(110 + len(name)) % 4) + prop + bytes(-len(prop) % 4)
    def patched(kern):
        rd = lz4_pack(cpio)
        img = bytearray(boot(kern))
        struct.pack_into("<I", img, 12, len(rd))
        return bytes(img) + k.padded(rd)

    rom = path("cust", "roms", "test1")
    os.makedirs(rom)
    os.makedirs(path("cust", "multiboot"))
    old = {"boot.img": patched(kernel(b"5.10.1")), "vendor_boot.img": full_vendor(base(B, b"old")),
           "dtbo.img": ROM_BO, "rom.dtb": b"oldtree"}
    old_cfg = r.set_tree(cfg, r.tree_lines(b"oldtree", b"olddrop")) + "  sum_kernel 00000000\n"
    k.CUST, k.BACKUP = path("cust"), path("backup")
    r.BOOTCONFIG, r.FDT = path("bc"), path("abl.dtb")
    r.slot_partition = lambda name: path({"vendor_boot": "ref_vb", "boot": "ref_boot", "dtbo": "ref_bo"}[name])
    k.sh = lambda *c: ("sky" if c[1] == "ro.product.device" else "") if c[0] == "getprop" else ""
    real_uname = os.uname
    os.uname = lambda: type("U", (), {"release": "5.10.260"})
    os.environ["SKY_MERGE_DT"] = merge_dt

    def flash(files):
        for name, data in old.items():
            r.write(os.path.join(rom, name), data)
        r.write(path("cust", "multiboot", "boot.cfg"), old_cfg.encode())
        with zipfile.ZipFile(path("k.zip"), "w") as z:
            z.writestr("anykernel.sh", "write_boot\n")
            for name, data in files.items():
                z.writestr(name, data)
        try:
            k.flash(path("k.zip"), path("work"), "imgtool", "lpunpack", "lpmake", True)
            return True
        except ValueError:
            return False

    assert flash({"Image": kernel(b"6.6.9"), "dtb": base(B, b"new-dtb")})
    tree = r.read(os.path.join(rom, "rom.dtb"))
    now = r.read(path("cust", "multiboot", "boot.cfg")).decode()
    assert b"new-dtb" in tree and "sum_dtb %08X" % sum32(tree) in now
    assert "sum_drop %08X" % sum32(r.read(os.path.join(rom, "main.drop"))) in now
    assert r.read(path("backup", "rom.dtb")) == b"oldtree"
    assert not flash({"dtb": base(A)})                      # wrong board: nothing is written
    assert r.read(os.path.join(rom, "rom.dtb")) == b"oldtree"
    assert r.read(os.path.join(rom, "vendor_boot.img")) == old["vendor_boot.img"]
    assert r.read(path("cust", "multiboot", "boot.cfg")).decode() == old_cfg
    os.uname = real_uname
print("rom_dtb: ok")
