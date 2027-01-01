#!/usr/bin/env python3
"""ARCHIVED. Made tests/fixtures.tar.gz from the last Python tools (run once, 2026-12-31).
Run from a tree that still has the Python at its old paths: python3 make_fixtures.py REPO"""
import gzip, io, os, random, shutil, struct, subprocess, sys, tarfile, tempfile, zipfile
repo = os.path.abspath(sys.argv[1]); os.chdir(repo)
sys.dont_write_bytecode = True
sys.path[:0] = [repo + "/" + d for d in ("tools", "ramdisk", "loader")]
fx = tempfile.mkdtemp()
def put(name, data):
    p = os.path.join(fx, name); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").write(data.encode() if isinstance(data, str) else data)
    return p
def py(*a):
    subprocess.run([sys.executable, "-B", *a], check=True, stdout=subprocess.DEVNULL)
def pad(b, n=4096): return b + bytes(-len(b) % n)

# builders shared with the old tests
ns = {}
exec(open("tests/test_rom_dtb.py").read().split("def stops")[0], ns)
dtb, vendor, dtbo, over, base, boot_of, kernel, be, ids = (ns[n] for n in
    ("dtb", "vendor", "dtbo", "over", "base", "boot", "kernel", "be", "ids"))
import patch_ramdisk as p
def entry(name, data, mode=0o100750):
    f = [1, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0]
    h = b"070701" + b"".join(b"%08X" % v for v in f) + name + b"\0"
    return h + bytes(p.pad(len(h), 4) - len(h)) + data + bytes(p.pad(len(data), 4) - len(data))
END = entry(b"TRAILER!!!", b"", 0)
def elf(text): return (b"\x7fELF" + bytes(14) + struct.pack("<H", 183) + text).ljust(4000, b"\1")
def abody(rd, k=5000, tail=65536):
    h = bytearray(4096); h[:8] = b"ANDROID!"
    struct.pack_into("<III", h, 8, k, len(rd), 0); struct.pack_into("<I", h, 40, 4)
    return bytes(h) + pad(b"K" * k) + rd + bytes(tail)

# ---- loader patch (test_patch, test_flash, test_sky_flash) ----
k = bytearray(9000); struct.pack_into("<I", k, 4, 0x14000000 | (0x1ffc >> 2)); k[56:60] = b"ARMd"
h = bytearray(4096); h[:8] = b"ANDROID!"
struct.pack_into("<II", h, 8, len(k), 100); struct.pack_into("<I", h, 40, 4)
rd = b"r" * 100
stock = bytes(h) + bytes(k).ljust(12288, b"\0") + rd.ljust(4096, b"\0") + bytes(1 << 20)
put("patch/boot.img", stock)
py("loader/patch_boot.py", fx + "/patch/boot.img", fx + "/patch/want.img")
put("patch/overwrite.img", stock[:-(1 << 20)] + b"AVB0" * 4096 * 8)
old = bytearray(bytes(k).ljust(12288, b"\0")) + struct.pack("<I", 0xD53BE009) + bytes(36)
struct.pack_into("<I", old, 4, 0x14000000 | ((12288 - 4) >> 2))
h2 = bytearray(h); struct.pack_into("<I", h2, 8, len(old))
put("patch/oldstub.img", bytes(h2) + pad(bytes(old)) + rd.ljust(4096, b"\0"))
# stock boot smaller than the slot, vbmeta right after the contents
c = stock[:4096 + 12288 + 4096]
vb = b"AVB0" + b"v" * 2000
foot = b"AVBf" + struct.pack(">IIQQQ", 1, 0, len(c), len(c), len(vb)) + bytes(28)
for name, size in (("patch/fit_slot.img", 4 << 20), ("patch/fit_stock.img", 3 << 20)):
    put(name, (c + vb).ljust(size - 64, b"\0") + foot)

# ---- ramdisk ----
prop = p.PROP_FILE
good = entry(b"init", b"old") + entry(prop, b"a=1\nro.gsid.image_running=0") + entry(b"other", b"keep") + END
new_init = b"\x7fELF" + bytes(14) + struct.pack("<H", 183) + b"sky: device setup failed" * 99
img = abody(p.lz4_pack(good))
put("ramdisk/boot.img", img); put("ramdisk/init", new_init)
put("ramdisk/want.img", p.patch(img, new_init))
for n, d in (("noprop", entry(b"init", b"old") + END), ("noinit", entry(b"other", b"x") + END),
             ("symlink", entry(b"init", b"/x", 0o120777) + END), ("badcpio", good[:50])):
    put("ramdisk/%s.img" % n, abody(p.lz4_pack(d)))
put("ramdisk/truncated.img", img[:12300]); put("ramdisk/corrupt.img", img[:12288] + b"XXXX" + img[12292:])

# ---- trim-dt ----
def tree(n, fill): return struct.pack(">II", 0xd00dfeed, n) + bytes([fill]) * (n - 8)
dtbs = b"".join(tree(3001 + i, i) for i in range(11))
vrd, table, bc = b"v" * 5000, b"t" * 216, b"bootconfig=1\n"
vh = bytearray(4096); vh[:8] = b"VNDRBOOT"
struct.pack_into("<II", vh, 8, 4, 4096); struct.pack_into("<I", vh, 24, len(vrd))
struct.pack_into("<II", vh, 2096, 2128, len(dtbs)); struct.pack_into("<4I", vh, 2112, len(table), 2, 108, len(bc))
put("trim/vendor_boot.img", bytes(vh) + b"".join(pad(x) for x in (vrd, dtbs, table, bc)) + b"AVBf" * 64)
ov = [tree(100 + i, i) for i in range(30)]
t = bytearray(struct.pack(">8I", 0xd7b7ab1e, 0, 32, 32, 30, 32, 4096, 0) + bytes(30 * 32))
for i, d in enumerate(ov):
    struct.pack_into(">8I", t, 32 + 32 * i, len(d), len(t), i, 7, 1 << 8, 2, 3, 4); t += d
put("trim/dtbo.img", bytes(t))
out = fx + "/trim/want"; os.makedirs(out)
py("tools/trim_dt.py", fx + "/trim/vendor_boot.img", fx + "/trim/dtbo.img", "--dtb", "8", "--dtbo", "27", "-o", out)
tb = bytearray(4096); tb[:8] = b"ANDROID!"; struct.pack_into("<II", tb, 8, 5000, 100); struct.pack_into("<I", tb, 40, 4)
tboot = bytes(tb) + b"k" * 8192 + b"r" * 100 + bytes(1 << 20)
put("trim/boot.img", tboot); put("trim/boot_short.img", tboot[:12300]); put("trim/junk.img", b"junk" * 2000)
w = put("trim/want_boot.img", tboot); py("tools/trim_dt.py", "--boot", w)

# ---- prepare-dtb ----
I = {"qcom,msm-id": struct.pack(">II", 0x238, 0x10000), "qcom,board-id": struct.pack(">II", 0, 0), "model": b"Base\0"}
b0 = dtb(("", I, [("soc", {"phandle": be(1)}, []), ("__symbols__", {"soc": b"/soc\0"}, [])]))
o0 = dtb(("", I, [("fragment@0", {"target": be(0xffffffff)}, [("__overlay__", {"added": b"yes\0"}, [])]),
                  ("__fixups__", {"soc": b"/fragment@0:target:0\0"}, [])]))
pv = bytearray(4096); pv[:8] = b"VNDRBOOT"
struct.pack_into("<II", pv, 8, 4, 4096); struct.pack_into("<II", pv, 2096, 2128, len(b0))
pd = struct.pack(">8I", 0xd7b7ab1e, 64 + len(o0), 32, 32, 1, 32, 4096, 0) + struct.pack(">8I", len(o0), 64, 0,0,0,0,0,0) + o0
put("prepare/vendor_boot.img", bytes(pv) + b0.ljust(4096, b"\0")); put("prepare/dtbo.img", pd)
py("tools/prepare_dtb.py", fx + "/prepare/vendor_boot.img", fx + "/prepare/dtbo.img",
   "--dtb", "0", "--dtbo", "0", "-o", fx + "/prepare/want.dtb")

# ---- abl hardware values ----
def hw(on, ver):
    return dtb(("", {}, [("soc", {}, [("timer", {"always-on": b""} if on else {}, []), ("qcom,wdt@17410000", {"status": ver}, [])])]))
put("abl_hw/abl", hw(True, b"disabled\0")); put("abl_hw/own", hw(False, b"okay\0"))

# ---- rom-fstab ----
import kernel_flash as kf
def centry(name, data):
    f = [0] * 13; f[1], f[6], f[11] = 0o100644, len(data), len(name) + 1
    head = b"070701" + b"".join(b"%08X" % v for v in f) + name + b"\0"
    return head + bytes(-len(head) % 4) + data + bytes(-len(data) % 4)
fstab = (b"/dev/block/by-name/userdata /data f2fs noatime latemount,formattable\n"
         b"/dev/block/by-name/metadata /metadata ext4 noatime wait,formattable\n"
         b"/dev/block/by-name/misc /misc emmc defaults defaults\n"
         b"/dev/block/by-name/persist /mnt/vendor/persist ext4 noatime wait\n")
hd = bytearray(4096); hd[:8] = b"VNDRBOOT"
struct.pack_into("<II", hd, 8, 4, 4096); struct.pack_into("<II", hd, 2096, 2128, 0); struct.pack_into("<IIII", hd, 2112, 108, 1, 108, 0)
put("fstab/vendor_boot.img", kf.vendor_write(hd, [[bytearray(108), p.lz4_pack(centry(b"first_stage_ramdisk/fstab.qcom", fstab))]], b"", b""))

# ---- pick-init ----
def meta(build, sdk): return "post-build=Redmi/x/sky:16/%s/eng:user/release-keys\npost-sdk-level=%s\n" % (build, sdk)
def ota(name, text):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(zipfile.ZipInfo("META-INF/com/android/metadata", (2026, 1, 1, 0, 0, 0)), text)
    put("pick/%s.zip" % name, b.getvalue())
for name, b, sdk in (("r1", "BP2A.250605.031", 36), ("r4", "BP4A.251205.006", 36), ("c1", "CP2A.260605.016", 37),
                     ("c2", "CP4A.261205.010", 37), ("bad_build", "BP3A.250905.014", 36), ("bad_sdk", "BP4A.251205.006", 37),
                     ("spoof", "AQ3A.240912.001", 37), ("spoof36", "AQ3A.240912.001", 36)):
    ota(name, meta(b, sdk))
ota("empty", ""); put("pick/junk.zip", b"junk")
def pboot(text):
    ram = p.lz4_pack(entry(p.PROP_FILE, text, 0o100644))
    hh = bytearray(4096); hh[:8] = b"ANDROID!"; struct.pack_into("<II", hh, 8, 0, len(ram)); struct.pack_into("<I", hh, 40, 4)
    return bytes(hh) + ram
for n, text in (("real", b"ro.bootimage.build.id=CP2A.260605.016\n"), ("none", b"ro.x=1\n"), ("odd", b"ro.bootimage.build.id=ZZ9A.000000.000\n")):
    put("pick/boot_%s.img" % n, pboot(text))

# ---- patch-init (stand-in for the Android 17 layout) ----
src = open("skytool/compare_init.py").read()
cns = {}
exec(src[src.index("def fn("):src.index("bad = 0")], cns)
for name, text in cns["FAKE"].items():
    put("patch_init/src/init/" + name, text)
for flag, d in (([], "want"), (["--debug-log"], "want_log")):
    shutil.copytree(fx + "/patch_init/src", fx + "/patch_init/" + d)
    py("ramdisk/patch_init.py", *flag, fx + "/patch_init/" + d)

# ---- rom-dtb ----
A, B = (0x1000b, 0), (0x1000b, 0x600)
ROM_VB = vendor([base(B, b"rom-B"), base(A, b"rom-A")])
ROM_BO = dtbo([over(A, b"rom-oA\0"), over(B, b"rom-oB\0")])
BC = 'androidboot.dtb_idx = "1"\nandroidboot.dtbo_idx = "0"\n'
def main_boot():
    hh = bytearray(4096); hh[:8] = b"ANDROID!"; hh[44:44 + 11] = b"main.boot=1"; return bytes(hh)
def extras(v, cmdline, bootconfig):
    v = bytearray(v) + bytes(-len(v) % 4096) + bootconfig
    v[28:28 + len(cmdline)] = cmdline; struct.pack_into("<I", v, 2124, len(bootconfig)); return bytes(v)
MAIN_VB = extras(vendor([base(A), base(B)]), b'main.ven=2 q="a b"', b"androidboot.main_only=1\nandroidboot.hardware=qcom\n")
def fdt(size):
    return dtb(("", ids(B), [("chosen", {"bootargs": b"abl\0"}, []), ("memory", {"device_type": b"memory\0"}, []),
        ("reserved-memory", {}, [("fw", {"reg": be(0, 0x80000000, 0, size), "no-map": b""}, [])])]))
for n, d in (("abl.dtb", fdt(0x100000)), ("wide.dtb", fdt(0x300000)), ("ref_vb", MAIN_VB), ("ref_boot", main_boot()),
             ("ref_bo", dtbo([over(B), over(A)])), ("bc", BC.encode()), ("boot.img", boot_of(kernel(b"6.6.166"))),
             ("boot_gz.img", boot_of(gzip.compress(kernel(b"5.10.9"), mtime=0))), ("kernel_510", kernel(b"5.10.9")),
             ("vendor_boot.img", ROM_VB), ("dtbo.img", ROM_BO), ("vb_one", vendor([base(A)])),
             ("vb_noreserve", vendor([base(B, reserve=False)])), ("vb_cut", ROM_VB[:4100])):
    put("rom_dtb/" + n, d)
# images for the sky_flash "another ROM" case; skytool picks the running kernel line at test time
for n, d in (("main_vb", vendor([base(A), base(B)])), ("main_bo", dtbo([over(B), over(A)])),
             ("rom_vb", vendor([base(B, b"rom-B"), base(A, b"rom-A")])), ("rom_bo", dtbo([over(A), over(B)])),
             ("fdt", fdt(0x100000)), ("bootconfig", BC.encode()), ("init", b"\x7fELF" + bytes(14) + struct.pack("<H", 183) + b"sky: device setup failed" * 9)):
    put("skyflash/" + n, d)
for n, d in (("boot", stock), ("vendor_boot", vendor([base(A), base(B)])), ("dtbo", dtbo([over(B), over(A)]))):
    put("skyflash/%s.good" % n, d)
rd = p.lz4_pack(entry(b"init", b"old") + entry(p.PROP_FILE, b"a=1\n") + END)
for ver in ("5.4.0", "5.10.0", "5.15.0", "6.1.0", "6.6.0", "6.8.0", "6.12.0", "6.17.0", "6.18.0"):
    hh = bytearray(boot_of(kernel(ver.encode()))); struct.pack_into("<I", hh, 12, len(rd))
    put("skyflash/rom_boot_%s" % ver.rsplit(".", 1)[0], bytes(hh) + rd + bytes(1 << 20))

# ---- change-init / remove-loader ----
def cboot(init, kern):
    r = p.lz4_pack(entry(b"init", init, 0o100755) + entry(p.PROP_FILE, b"a=1\n") + END)
    hh = bytearray(4096); hh[:8] = b"ANDROID!"; struct.pack_into("<II", hh, 8, len(kern), len(r)); struct.pack_into("<I", hh, 40, 4)
    return bytes(hh) + kern.ljust(8192, b"\0") + pad(r)
kern = bytes(range(256)) * 20
rnd = random.Random(1)
orig = cboot(elf(b"sky: device setup failed"), kern)
new = elf(b"sky: device setup failed sky debug log" + bytes(rnd.getrandbits(8) for _ in range(3000)))
put("change/boot.img", orig); put("change/new", new); put("change/notsky", elf(b"other"))
put("change/boot.cfg", "entry rom\n  sum_kernel   11111111\n  sum_ramdisk  22222222\n")
s = cboot(elf(b"x"), kern).ljust(65536, b"\0")
r = s[12288:12288 + struct.unpack_from("<I", s, 12)[0]]
slot = bytearray(s[:4096]); struct.pack_into("<I", slot, 8, len(kern) + 4000)
slot += bytearray(64) + kern[64:] + b"SKY LOADER B23".ljust(4000, b"\0")
slot = bytes(slot).ljust(12288, b"\0") + pad(r)
put("change/slot.img", slot.ljust(65536, b"\0")); put("change/stock_boot.img", s)
# what the old inline Python wrote
full = p.patch(orig + bytes(32 << 20), new)
ks, rs = struct.unpack_from("<II", full, 8)
want = full[:4096 + (ks + 4095) // 4096 * 4096 + (rs + 4095) // 4096 * 4096]
put("change/want.img", want)
import sums
put("change/want.cfg", "entry rom\n  sum_kernel   11111111\n  sum_ramdisk  %08X\n" % sums.sum32(want[12288:12288 + rs]))

# ---- tools ----
info = bytearray(64); info[:8] = b"ANDROID!"
struct.pack_into("<I", info, 16, (15 << 25) | (26 << 4) | 3); struct.pack_into("<I", info, 40, 4)
put("tools/boot_info.img", bytes(info).ljust(4096, b"\0"))

# ---- vendor-log / permissive ----
vns = {"__file__": repo + "/tests/test_vendor_log.py", "__name__": "v"}
exec(open("tests/test_vendor_log.py").read(), vns)
os.makedirs(fx + "/vlog"); vns["fake_super"](fx + "/vlog/super"); vns["fake_super"](fx + "/vlog/super_broken", True)
import permissive
def pvb(bc):
    hh = bytearray(4096); hh[:8] = b"VNDRBOOT"
    for off, val in ((8, 4), (12, 4096), (24, 5000), (2096, 2128), (2100, 100), (2112, 108), (2124, len(bc))):
        struct.pack_into("<I", hh, off, val)
    return bytes(hh) + pad(b"R" * 5000) + pad(b"D" * 100) + pad(b"T" * 108) + pad(bc)
ok = pvb(b"androidboot.hardware=qcom\n")
put("permissive/vendor_boot.img", ok)
for n, d in (("enforcing", pvb(b"androidboot.selinux=enforcing\n")), ("junk", b"junk" * 2000),
             ("cut", pvb(b"a=b\n")[:20481]), ("big", pvb(b"a=b\n" * 4096))):
    put("permissive/%s.img" % n, d)
w = put("permissive/want.img", ok)
# the same edit the tool makes: one line appended to the bootconfig section
out = bytearray(ok); nb = b"androidboot.hardware=qcom\n" + permissive.LINE
struct.pack_into("<I", out, 2124, len(nb)); out[20480:20480 + 4096] = pad(nb)
put("permissive/want.img", bytes(out))

# ---- loader C test: files of the fake cust, and one folder per variant ----
work = tempfile.mkdtemp()
m = open("tests/mkfixtures.py").read()
# fixed filler instead of os.urandom, so the archive is small and repeatable
m = m.replace("os.urandom(4 << 20)", "bytes(range(251)) * (4 << 20) if False else (bytes(range(251)) * 16720)[:4 << 20]")
m = m.replace("os.urandom(5000)", "(bytes(range(241)) * 21)[:5000]")
m = m.replace('img = out + "/cust.img"', 'def snap(name):\n    d = out + "/var/" + name\n    os.makedirs(d, exist_ok=True)\n    for f in ("multiboot/boot.cfg", "roms/test1/rom.dtb"):\n        shutil.copy(os.path.join(tree, f), d)\nimg = out + "/cust.img"')
m = m.replace('subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-d", tree, img, "64M"], check=True)', 'snap("cust")')
m = m.replace('subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-d", tree, out + "/cust_" + name + ".img", "64M"], check=True)', 'snap("cust_" + name)')
m = m.replace("import os, struct, subprocess, sys", "import os, shutil, struct, subprocess, sys")
sys.argv = ["mkfixtures", work]
exec(compile(m, "mkfixtures", "exec"), {"__name__": "mk"})
shutil.copytree(work, fx + "/stub", ignore=shutil.ignore_patterns("*.img") if False else None)

def clean(ti):
    ti.mtime = 0; ti.uid = ti.gid = 0; ti.uname = ti.gname = ""; return ti
with open("tests/fixtures.tar.gz", "wb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as g, tarfile.open(fileobj=g, mode="w") as tf:
    for n in sorted(os.listdir(fx)):
        tf.add(os.path.join(fx, n), n, filter=clean)
shutil.rmtree(fx); shutil.rmtree(work)
