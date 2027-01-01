"""kernel_flash.py with fake images and fake phone commands."""
import gzip, os, struct, subprocess, sys, tempfile, zipfile
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import kernel_flash as k
from patch_ramdisk import has_prop, lz4_pack, lz4_unpack
PROP_FILE = "system/etc/ramdisk/build.prop"

def bad(f, *a):
    try:
        f(*a)
    except (ValueError, IndexError, struct.error):
        return
    raise AssertionError("accepted bad input: " + f.__name__)

def kernel(tag):
    h = bytearray(64)
    struct.pack_into("<QQ", h, 8, 0, 0x20000)
    h[56:60] = b"ARM\x64"
    return bytes(h) + tag * 3000

def cpio(files):
    out = b""
    for name, data in files + [("TRAILER!!!", b"")]:
        f = [0] * 13
        f[1], f[6], f[11] = 0o100644, len(data), len(name) + 1
        e = b"070701" + b"".join(b"%08X" % v for v in f) + name.encode() + b"\0"
        out += e + bytes(-len(e) % 4) + data + bytes(-len(data) % 4)
    return out

def boot(kern, ramdisk):
    h = bytearray(4096)
    h[:8] = b"ANDROID!"
    struct.pack_into("<II", h, 8, len(kern), len(ramdisk))
    struct.pack_into("<I", h, 40, 4)
    return bytes(h) + k.padded(kern) + k.padded(ramdisk)

def vendor(frags):
    h = bytearray(4096)
    h[:8] = b"VNDRBOOT"
    struct.pack_into("<II", h, 8, 4, 4096)
    struct.pack_into("<II", h, 2096, 2128, 100)
    struct.pack_into("<III", h, 2112, 108 * len(frags), len(frags), 108)
    struct.pack_into("<I", h, 2124, 4)
    entries = []
    for kind, data in frags:
        e = bytearray(108)
        struct.pack_into("<I", e, 8, kind)
        entries.append([e, data])
    return k.vendor_write(h, entries, b"d" * 100, b"a=b\n")

FSTAB = b"system /system erofs ro wait\nvendor_dlkm /vendor_dlkm erofs ro wait\nsystem_dlkm /system_dlkm erofs ro wait\n"
BOOT = boot(kernel(b"o"), lz4_pack(cpio([("init", b"sky: device setup failed"), (PROP_FILE, b"ro.gsid.image_running=1\npersist.sys.disable_rescue=true\n")])))
VB = vendor([(1, lz4_pack(cpio([("first_stage_ramdisk/fstab.qcom", FSTAB)]))), (3, lz4_pack(cpio([("old.ko", b"1")])))])

c = k.config("#!/sbin/sh\nflash kernel = true\nkernel image = Image\n")
assert c["flash_kernel"] and c["kernel_image"] == "Image" and not c["flash_dtbo"]
for text in ("", "flash_kernel=yes", "rm -rf /", "flash_boot=true", "flash_vendor_dlkm=true\nremove_vendor_dlkm=true"):
    bad(k.config, text)

new = kernel(b"n")
for packed in (new, gzip.compress(new), lz4_pack(new)):
    assert k.raw_kernel(packed) == new
for wrong in (b"x" * 100, gzip.compress(new)[:-5], gzip.compress(new) + b"dtb", lz4_pack(new)[:20]):
    bad(k.raw_kernel, wrong)

out = k.replace_kernel(BOOT, new + bytes(9000))
assert k.boot_parts(out) == k.boot_parts(BOOT) and k.has_patched_init(out) and out[4096:4096 + len(new)] == new
bad(k.replace_kernel, BOOT[:5000], new)

v = k.new_vendor_boot(VB, cpio([("new.ko", b"2" * 500)]), ["vendor_dlkm"])
_, frags, dtb, bc = k.vendor_read(v)
platform = lz4_unpack(frags[0][1])
assert b"/vendor_dlkm" not in platform and b"/system_dlkm" in platform
assert b"new.ko" in lz4_unpack(frags[1][1]) and dtb == b"d" * 100 and bc == b"a=b\n"
bad(k.new_vendor_boot, vendor([(1, frags[0][1])]), cpio([]), [])
bad(k.new_vendor_boot, VB, b"junk" * 10, [])
bad(k.vendor_read, VB[:6000])

cfg = "entry main\n  type slot\nentry rom\n  sum_kernel 1\n  sum_dtb 2\n"
assert k.new_cfg(cfg, {"sum_kernel": 255}) == cfg.replace("sum_kernel 1", "sum_kernel   000000FF")

# AnyKernel3 style script
names = {"Image.gz", "dtbo.img", "dtb", "dlkm.cpio", "vendor_dlkm.img", "my boot.img", "vendor_boot.img"}
AK = """### AnyKernel3
properties() { '
kernel.string=Test; kernel
do.devicecheck=1
device.name1=sky
'; } # end properties
attributes() {
set_perm_recursive 0 0 755 644 $ramdisk/*;
}
BLOCK=boot;
IS_SLOT_DEVICE=1;
. tools/ak3-core.sh;
ui_print "a; b";
dump_boot;
write_boot; # all files in the zip
"""
files, removed, msgs = k.anykernel(AK, names)
assert files == {"kernel": "Image.gz", "dtb": "dtb", "dlkm": "dlkm.cpio", "dtbo": "dtbo.img",
                 "vendor_dlkm": "vendor_dlkm.img"} and not removed and msgs == ["Test; kernel", "a; b"]
files, removed, _ = k.anykernel('flash_generic boot "my boot.img"; flash_generic vendor_boot\r\nremove_dlkm system_dlkm\r\n', names)
assert files == {"boot": "my boot.img", "vendor_boot": "vendor_boot.img"} and removed == ["system_dlkm"]
for text in ("", "dd if=x of=/dev/block/by-name/boot", "flash_generic super", "flash_generic vbmeta", "write_boot; rm x",
             "block=boot rm", "flash_boot && reboot", "if true; then", "ui_print 'x", "abort no", "flash_dtb missing",
             "flash_dtbo\nflash_dtbo dtb", "flash_generic vendor_dlkm\nremove_dlkm vendor_dlkm",
             AK.replace("name1=sky", "name1=pipa")):
    bad(k.anykernel, text, names)
bad(k.anykernel, "flash_boot", {"Image", "Image.gz"})
bad(k.anykernel, "write_boot", set())

def tree(n):
    return b"\xd0\x0d\xfe\xed" + struct.pack(">I", 64) + bytes([n]) * 56
assert k.trees(tree(1) + tree(2)) == 2
for wrong in (b"", b"x" * 64, tree(1)[:-1], tree(1) + b"junk"):
    bad(k.trees, wrong)
d = tree(7) * 80                                    # longer than one page
v = k.new_vendor_boot(VB, None, [], d)
_, frags2, dtb2, bc2 = k.vendor_read(v)
assert dtb2 == d and bc2 == b"a=b\n" and [f[1] for f in frags2] == [f[1] for f in k.vendor_read(VB)[1]]

GOOD_VB = k.new_vendor_boot(VB, None, [], tree(1))
assert k.vendor_read(k.whole_vendor_boot(GOOD_VB))[2] == tree(1)
keyed = k.vendor_write(*k.vendor_read(GOOD_VB)[:3], b"a=b\nandroidboot.init_fatal_reboot_target=recovery\n")
assert k.vendor_read(k.whole_vendor_boot(keyed))[3] == b"a=b\n"
bad(k.whole_vendor_boot, VB)                        # dtb is not a tree
one = k.vendor_write(*[k.vendor_read(GOOD_VB)[0], k.vendor_read(GOOD_VB)[1][:1], tree(1), b""])
bad(k.whole_vendor_boot, one)                       # no dlkm ramdisk

OLD = boot(kernel(b"o"), lz4_pack(cpio([("init", b"\x7fELF" + bytes(14) + b"\xb7\x00" + b"sky: device setup failed"), (PROP_FILE, b"a=1\n")])))
STOCK = boot(gzip.compress(kernel(b"s")), lz4_pack(cpio([("init", b"stock"), ("keep", b"k"), (PROP_FILE, b"a=1\n")])))
out = k.new_boot(STOCK, OLD)
assert k.has_patched_init(out) and out[4096:4096 + 3064] == kernel(b"s")
assert has_prop(lz4_unpack(k.boot_parts(out)))
# a new boot.img that already has the init still gets the property
assert has_prop(lz4_unpack(k.boot_parts(k.new_boot(OLD, OLD))))
assert k.cpio_init(lz4_unpack(k.boot_parts(out))) == k.cpio_init(lz4_unpack(k.boot_parts(OLD)))
assert b"keep" in lz4_unpack(k.boot_parts(out))
bad(k.new_boot, STOCK, STOCK)
bad(k.new_boot, STOCK[:5000], OLD)

# whole run with fake phone commands
EROFS = bytes(1024) + b"\xe2\xe1\xf5\xe0" + bytes(1020)
def run(flash_sh, files, fail=None, script="flash.sh"):
    with tempfile.TemporaryDirectory() as t:
        k.CUST, k.BACKUP = t + "/cust", t + "/backup"
        rom = k.CUST + "/roms/test1"
        os.makedirs(rom)
        os.makedirs(k.CUST + "/multiboot")
        for n, d in zip(k.IMAGES, (BOOT, VB, b"dtbo")):
            k.write(rom + "/" + n, d)
        k.write(k.CUST + "/multiboot/boot.cfg", b"entry rom\n  sum_kernel 00000000\n")
        with zipfile.ZipFile(t + "/k.zip", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(script, flash_sh)
            for n, d in files.items():
                z.writestr(n, d)
        calls = []
        def fake(*cmd):
            calls.append(" ".join(cmd))
            if cmd[0] == "getprop":
                return "sky" if cmd[1] == "ro.product.device" else ""
            if cmd[0] == "blockdev":
                return str(1 << 20)
            if cmd[0] == "lpunpack":
                for n in ("system_a", "vendor_a", "vendor_dlkm_a"):
                    k.write(cmd[2] + "/" + n + ".img", EROFS)
            if cmd[0] == "lpmake":
                k.write(cmd[-1], b"super")
            if fail and " ".join(cmd).startswith(fail):
                raise subprocess.CalledProcessError(1, cmd)
            return "/dev/fake"
        k.sh, k.vendor_fstabs = fake, lambda *a: calls.append("vendor fstab")
        k.shutil.disk_usage = lambda p: type("U", (), {"free": 1 << 40})
        try:
            k.flash(t + "/k.zip", t + "/work", "imgtool", "lpunpack", "lpmake", True)
            ok = True
        except (ValueError, subprocess.CalledProcessError):
            ok = False
        return ok, k.read(rom + "/boot.img"), k.read(k.CUST + "/multiboot/boot.cfg"), calls

ok, b, text, calls = run("flash_kernel=true", {"kernel": new})
assert ok and b[4096:4096 + len(new)] == new and b"00000000" not in text
assert not any(c.startswith("imgtool") for c in calls)
both = "flash_kernel=true\nflash_vendor_dlkm=true"
ok, b, text, calls = run(both, {"kernel": new, "vendor_dlkm.img": EROFS})
assert ok and "imgtool write super" in " ".join(calls) and any("vendor_dlkm_a" in c for c in calls)
ok, b, text, calls = run("remove_vendor_dlkm=true", {})
assert ok and "vendor fstab" in calls and not any("vendor_dlkm_a" in c for c in calls)
for fail in ("lpunpack", "lpmake", "imgtool write", "imgtool verify"):
    ok, b, text, calls = run(both, {"kernel": new, "vendor_dlkm.img": EROFS}, fail)
    assert not ok and b == BOOT and b"00000000" in text, fail
    if fail.startswith("imgtool"):
        assert calls.count("imgtool delete super") == 2, fail
    else:
        assert "imgtool delete super" not in calls
for flash_sh, files in ((both, {"kernel": new}), (both, {"kernel": new, "vendor_dlkm.img": b"x" * 4096}),
                        ("flash_kernel=true", {"kernel": b"junk"})):
    ok, b, text, calls = run(flash_sh, files)
    assert not ok and b == BOOT and "imgtool delete super" not in calls
ok, b, text, calls = run("write_boot", {"Image": new, "vendor_dlkm.img": EROFS, "dtb": tree(3)}, script="anykernel.sh")
assert ok and b[4096:4096 + len(new)] == new and "imgtool write super" in " ".join(calls)
ok, b, text, calls = run("flash_generic vendor_boot\nflash_generic dtbo",
                         {"vendor_boot.img": GOOD_VB, "dtbo.img": b"\xd7\xb7\xab\x1e1234"}, script="anykernel.sh")
assert ok and b == BOOT and not any(c.startswith("imgtool") for c in calls)
ok, b, text, calls = run("write_boot\ndd if=a of=b", {"Image": new}, script="anykernel.sh")
assert not ok and b == BOOT and not any(c.startswith("mount") for c in calls)
print("kernel: ok")
