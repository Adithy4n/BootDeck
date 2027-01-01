#!/usr/bin/env python3
"""Run each Python script and its skytool port on the same input, good and damaged. usage: compare_more.py SKYTOOL"""
import os, random, shutil, struct, subprocess, sys, tempfile, zipfile
tool = os.path.abspath(sys.argv[1])
root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, root + "/abandoned/python")
from patch_ramdisk import lz4_pack
random.seed(2)
pad = lambda b: b + bytes(-len(b) % 4096)
count = {}

def rd(path):
    if os.path.isdir(path):
        return {f: rd(os.path.join(path, f)) for f in sorted(os.listdir(path))}
    return open(path, "rb").read() if os.path.exists(path) else None

def put(path, data):
    open(path, "wb").write(data)

def both(name, script, pargs, rargs, outs=(), setup=lambda: None):
    """Same accept/refuse; on success the same stdout and the same output files."""
    res = []
    for cmd in ([sys.executable, root + "/" + script] + pargs, [tool] + rargs):
        for o in outs:
            shutil.rmtree(o) if os.path.isdir(o) else os.path.exists(o) and os.remove(o)
        setup()
        p = subprocess.run(cmd, capture_output=True)
        assert b"panicked" not in p.stderr, (name, p.stderr)
        ok = p.returncode == 0
        res.append((ok, p.stdout if ok else None, [rd(o) for o in outs] if ok else None, p.stderr))
    a, b = res
    assert a[:3] == b[:3], "%s differs\npython: %r %r\nrust: %r %r" % (name, a[:2], a[3][-300:], b[:2], b[3][-300:])
    n = count.setdefault(name, [0, 0])
    n[0 if a[0] else 1] += 1

def variants(data):
    """The good input, then truncated and corrupted copies."""
    yield data
    for cut in (0, 7, 100, 4095, 4097, len(data) // 2, len(data) - 1):
        yield data[:cut]
    for _ in range(40):
        d = bytearray(data)
        at = random.choice((random.randrange(min(48, len(d))), random.randrange(len(d))))
        if len(d) > 2130 and random.random() < .4:
            at = random.choice((random.randrange(2096, 2128), random.randrange(1580, 1584)))
        d[at] = random.choice((0, 1, 255, random.randrange(256)))
        yield bytes(d)

def entry(name, data):
    f = [1, 0o100644, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0]
    head = b"070701" + b"".join(b"%08x" % v for v in f) + name + b"\0"
    return head + bytes(-len(head) % 4) + data + bytes(-len(data) % 4)

def vendor(ramdisk, dtb=b"", config=b"a=1\n"):
    table = bytearray(108)
    struct.pack_into("<II", table, 0, len(ramdisk), 0)
    h = bytearray(4096)
    h[:8] = b"VNDRBOOT"
    struct.pack_into("<II", h, 8, 4, 4096)
    struct.pack_into("<I", h, 24, len(ramdisk))
    struct.pack_into("<II", h, 2096, 2128, len(dtb))
    struct.pack_into("<IIII", h, 2112, 108, 1, 108, len(config))
    return bytes(h) + pad(ramdisk) + pad(dtb) + pad(bytes(table)) + config

def boot(kernel, ramdisk, sig=b""):
    h = bytearray(4096)
    h[:8] = b"ANDROID!"
    struct.pack_into("<II", h, 8, len(kernel), len(ramdisk))
    struct.pack_into("<I", h, 16, (16 << 25) | (26 << 4) | 9)
    struct.pack_into("<I", h, 40, 4)
    struct.pack_into("<I", h, 1580, len(sig))
    return bytes(h) + pad(kernel) + pad(ramdisk) + pad(sig)

def fdt(model, msm):
    strings = b"model\0qcom,msm-id\0qcom,board-id\0"
    prop = lambda off, v: struct.pack(">III", 3, len(v), off) + v + bytes(-len(v) % 4)
    body = (struct.pack(">I", 1) + bytes(4) + prop(0, model) + prop(6, msm) + prop(18, b"\0\0\0\x0b")
            + struct.pack(">II", 2, 9))
    size = 40 + len(body) + len(strings)
    head = struct.pack(">10I", 0xd00dfeed, size, 40, 40 + len(body), 0, 17, 16, 0, len(strings), len(body))
    return head + body + strings

def dtbo(trees):
    at, entries, blobs = 32 + 32 * len(trees), b"", b""
    for i, d in enumerate(trees):
        entries += struct.pack(">8I", len(d), at + len(blobs), i, 0, 0, 0, 0, 0)
        blobs += d
    return struct.pack(">8I", 0xd7b7ab1e, at + len(blobs), 32, 32, len(trees), 32, 4096, 0) + entries + blobs

with tempfile.TemporaryDirectory() as t:
    os.chdir(t)
    good = boot(os.urandom(5000), os.urandom(3000))
    for d in variants(good):
        put("in", d)
        both("rom-info", "abandoned/python/rom_info.py", ["in"], ["rom-info", "in"])
    blob = os.urandom((1 << 20) + 5)
    put("in", blob)
    both("sum1mb", "abandoned/python/sum1mb.py", ["in"], ["sum1mb", "in"])

    for d in variants(vendor(os.urandom(3000), fdt(b"a", b"1234") * 3)):
        put("in", d)
        both("vbinfo", "abandoned/python/vbinfo.py", ["in"], ["vbinfo", "in"])

    fstab = ("# c\r\n/dev/block/bootdevice/by-name/userdata /data f2fs noatime wait,formattable,avb=x,fileencryption=a\n"
             "/dev/block/by-name/metadata /metadata ext4 noatime wait,formattable\n"
             "/dev/block/by-name/misc /misc emmc defaults formattable,avb_keys=/a\n"
             "system /system erofs ro avb,logical\n/dev/block/by-name/persist /mnt/vendor/persist ext4 ro wait\n\n")
    tabs = [fstab, fstab.replace("misc", "other"), "", fstab.replace("/dev/block/by-name/misc", "/dev/block/xby-name/misc"),
            fstab.replace(" ", "\t"), "a b c d avb\n"]
    for text in tabs:
        put("in", text.encode())
        both("clean-fstab", "abandoned/python/clean_fstab.py", ["in", "out"], ["clean-fstab", "in", "out"], ["out"])
        both("sky-fstab", "abandoned/python/sky_fstab.py", ["in", "out"], ["sky-fstab", "in", "out"], ["out"])
        cpio = entry(b"first_stage_ramdisk/fstab.qcom", text.encode()) + entry(b"x", b"y")
        put("in", vendor(lz4_pack(cpio)))
        both("rom-fstab", "abandoned/python/rom_fstab.py", ["in"], ["rom-fstab", "in"])
    cpio = entry(b"fstab.qcom", fstab.encode())
    for d in variants(vendor(lz4_pack(cpio))):
        put("in", d)
        both("rom-fstab", "abandoned/python/rom_fstab.py", ["in"], ["rom-fstab", "in"])

    for size in (0, 1, 3):
        os.makedirs("imgs", exist_ok=True)
        for i, n in enumerate(("system", "system_ext", "product", "vendor", "vendor_dlkm", "system_dlkm", "odm")[:size * 3]):
            put("imgs/%s.img" % n, os.urandom(1000 + i * 700000))
        both("check-images", "abandoned/python/check_images.py", ["imgs"], ["check-images", "imgs"])
        both("make-super", "abandoned/python/make_super.py", ["imgs", "out"], ["make-super", "imgs", "out"])
    put("imgs/vendor.img", b"\x3a\xff\x26\xed" + bytes(100))
    both("check-images", "abandoned/python/check_images.py", ["imgs"], ["check-images", "imgs"])
    both("make-super", "abandoned/python/make_super.py", ["imgs", "out"], ["make-super", "imgs", "out"])

    # fit-boot: no footer, footer with vbmeta close to the end of the image, and far from it
    base = boot(os.urandom(5000), os.urandom(3000))
    n = 8 << 20
    imgs = [base]
    for off in (len(base), len(base) + (2 << 20)):
        d = bytearray(base) + bytes(off + 8192 - len(base))
        d[off:off + 4] = b"AVB0"
        foot = bytearray(64)
        foot[:4] = b"AVBf"
        struct.pack_into(">QQ", foot, 20, off, 2000)
        imgs.append(bytes(d + foot))
    for img in imgs:
        for d in variants(img):
            put("in", d)
            for limit in (n, len(d), len(d) - 1):
                if limit > 0:
                    both("fit-boot", "abandoned/python/fit_boot.py", ["in", "out", str(limit)], ["fit-boot", "in", "out", str(limit)], ["out"])

    kernel = os.urandom(9000)
    stock = boot(kernel, b"old")
    loaded = bytearray(kernel) + b"SKY LOADER" + os.urandom(5000)
    loaded[:64] = os.urandom(64)
    slot = boot(bytes(loaded), os.urandom(7000), os.urandom(100)) + os.urandom(65536)
    put("stock", stock)
    for d in variants(slot):
        put("slot", d)
        both("unloader", "abandoned/python/unloader.py", ["slot", "stock", "out"], ["unloader", "slot", "stock", "out"], ["out"])
    put("slot", slot)
    for d in variants(stock):
        put("stock", d)
        both("unloader", "abandoned/python/unloader.py", ["slot", "stock", "out"], ["unloader", "slot", "stock", "out"], ["out"])

    P = "ro.crypto.metadata_init_delete_all_keys.enabled"
    cases = [P + "=false\n", P + "=true\n", "  " + P + " ?=  1 \r\nx=y\n", P + "=\n", P + "= off \n" + P + "=yes",
             "#" + P + "=true\n", P + "x=true\n", "a=b\n"]
    for i, text in enumerate(cases):
        for name in ("a.prop", "prop.default", "a.rc", "a.txt"):
            def setup():
                os.makedirs("tree/sub")
                put("tree/sub/" + name, text.encode())
            for mode in ("check", "fix"):
                both("prop-guard", "abandoned/python/prop_guard.py", [mode, "tree"], ["prop-guard", mode, "tree"], ["tree"], setup)

    for bid in ("BP2A.250605.031", "BP4A.1.2", "CP2A.x", "ZZ9Z.1.1", "bad", None):
        for post in ("a/b/c:16/BP2A.250605.031/x:user/release-keys", "a:15/AQ3A.240912.001/y", "junk"):
            for sdk in ("36", "37"):
                with zipfile.ZipFile("ota.zip", "w", zipfile.ZIP_DEFLATED) as z:
                    z.writestr("META-INF/com/android/metadata", "post-build=%s\npost-sdk-level=%s\n" % (post, sdk))
                prop = b"a=1\n" + (b"ro.bootimage.build.id=%s\n" % bid.encode() if bid else b"")
                put("in", boot(b"k", lz4_pack(entry(b"system/etc/ramdisk/build.prop", prop))))
                both("pick-init", "abandoned/python/pick_init.py", ["ota.zip", "in"], ["pick-init", "ota.zip", "in"])
                both("pick-init", "abandoned/python/pick_init.py", ["ota.zip"], ["pick-init", "ota.zip"])

    trees = [fdt(b"one\0", b"1111"), fdt(b"two\0", b"2222"), fdt(b"three\0", b"3333")]
    v, o = vendor(os.urandom(3000), b"".join(trees)), dtbo(trees)
    put("ref_v", vendor(b"r", trees[2] + trees[0]))
    put("ref_o", dtbo(trees[::-1]))
    def outdir():
        os.makedirs("out", exist_ok=True)
    for vd, od in [(x, o) for x in variants(v)] + [(v, x) for x in variants(o)]:
        put("v", vd)
        put("o", od)
        for extra in ([], ["--ref", "ref_v", "ref_o"]):
            a = ["v", "o", "--dtb", "1", "--dtbo", "0", "-o", "out"] + extra
            both("trim-dt", "abandoned/python/trim_dt.py", a, ["trim-dt"] + a, ["out"], outdir)
    for d in variants(boot(os.urandom(5000), os.urandom(3000), b"s" * 50)):
        def reset(d=d):
            put("b", d)
        both("trim-dt --boot", "abandoned/python/trim_dt.py", ["--boot", "b"], ["trim-dt", "--boot", "b"], ["b"], reset)

print("%-16s %8s %8s" % ("command", "accepted", "refused"))
for name, (good, bad) in count.items():
    print("%-16s %8d %8d" % (name, good, bad))
print("all identical")

# patch-boot: same bytes as patch_boot.py, on a fake v4 boot image
import os, re, struct, subprocess, sys, tempfile
_tool_src = os.path.abspath(__file__)
_tool = os.path.abspath(sys.argv[1])
_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "abandoned", "python", "patch_boot.py")
with tempfile.TemporaryDirectory() as t:
    boot, a, b = (os.path.join(t, n) for n in ("boot", "out.py", "out.rs"))
    kernel = bytearray(20000)
    struct.pack_into("<I", kernel, 4, 0x14000000 | (0x2000 - 4) // 4)
    struct.pack_into("<I", kernel, 0x2000, 0xD503201F)
    struct.pack_into("<Q", kernel, 16, 0x10000)
    kernel[56:60] = b"ARMd"
    head = bytearray(4096)
    head[:8] = b"ANDROID!"
    struct.pack_into("<II", head, 8, len(kernel), 5000)
    struct.pack_into("<I", head, 40, 4)
    with open(boot, "wb") as f:
        f.write(bytes(head) + kernel + bytes(-len(kernel) % 4096) + b"r" * 5000 + bytes(1 << 20))
    # the reference is frozen: give it the loader that skytool was built with
    stub = open(os.path.join(os.path.dirname(_tool_src), "..", "loader", "stub.bin"), "rb").read().hex()
    ref = os.path.join(t, "patch_boot.py")
    text, n = re.subn(r'STUB = bytes\.fromhex\(\n(?:    "[0-9a-f]*"\)?\n)+',
                      lambda m: 'STUB = bytes.fromhex(\n    "' + stub + '")\n', open(_py).read())
    assert n == 1
    open(ref, "w").write(text)
    subprocess.run([sys.executable, ref, boot, a], check=True)
    subprocess.run([_tool, "patch-boot", boot, b], check=True)
    with open(a, "rb") as x, open(b, "rb") as y:
        assert x.read() == y.read(), "patch-boot differs"
print("patch-boot matches the Python")
