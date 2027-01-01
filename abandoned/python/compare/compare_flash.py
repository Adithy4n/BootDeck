#!/usr/bin/env python3
"""kernel_flash.py and skytool kernel-flash on the same zips, with fake phone commands. usage: compare_flash.py SKYTOOL
Run it only in a throwaway container: it writes /mnt/cust and /sdcard."""
import contextlib, gzip, io, os, shutil, struct, subprocess, sys, tempfile, zipfile
tool = os.path.abspath(sys.argv[1])
root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
src = open(root + "/abandoned/python/tests/test_kernel.py").read()
g = {"__file__": root + "/abandoned/python/tests/test_kernel.py"}
exec(src.split("# whole run with fake phone commands")[0], g)       # reuse the image builders and fixtures
kernel, boot, vendor, cpio, tree, lz4 = (g[n] for n in ("kernel", "boot", "vendor", "cpio", "tree", "lz4_pack"))
k = g["k"]
assert not os.path.exists("/mnt/cust") and not os.path.exists("/sdcard"), "not a throwaway container"

bin_ = tempfile.mkdtemp()
for name, body in (("getprop", '[ "$1" = ro.product.device ] && echo sky; true'), ("mount", "true"), ("umount", "true")):
    open(f"{bin_}/{name}", "w").write("#!/bin/sh\n" + body + "\n")
    os.chmod(f"{bin_}/{name}", 0o755)
env = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"])
env.pop("SKY_MERGE_DT", None)

VB = k.new_vendor_boot(g["VB"], None, [], tree(1))
BOOT = g["BOOT"]
DTBO = b"\xd7\xb7\xab\x1e" + bytes(60)
CFG = "entry main\n  type slot\nentry rom\n  sum_kernel 1\n  sum_vramdisk 2\n  sum_ramdisk 3\n"
new = kernel(b"n")
STOCK = g["STOCK"]
zips = {
    "kernel": ("anykernel.sh", "flash_boot\n", {"Image": new}),
    "gz": ("anykernel.sh", g["AK"].replace("write_boot", "flash_kernel"), {"Image.gz": gzip.compress(new)}),
    "lz4": ("anykernel.sh", "flash_boot", {"Image.lz4": lz4(new)}),
    "all": ("anykernel.sh", "write_boot", {"Image": new, "dtb": tree(2), "dlkm.cpio": cpio([("n.ko", b"2" * 99)]), "dtbo.img": DTBO}),
    "boot": ("anykernel.sh", "flash_generic boot", {"boot.img": STOCK}),
    "bootok": ("anykernel.sh", "flash_generic boot", {"boot.img": g["OLD"]}),
    "vboot": ("anykernel.sh", "flash_generic vendor_boot", {"vendor_boot.img": VB}),
    "flashsh": ("flash.sh", "flash kernel = true\nkernel image = 'K'\n", {"K": new}),
    "badline": ("anykernel.sh", "dd if=x of=y", {}),
    "badquote": ("anykernel.sh", "ui_print 'x", {}),
    "nothing": ("flash.sh", "", {}),
    "badkernel": ("anykernel.sh", "flash_boot", {"Image": b"x" * 100}),
    "wrongdev": ("anykernel.sh", g["AK"].replace("name1=sky", "name1=pipa"), {}),
    "noscript": ("readme", "x", {}),
}

def tree_of(d):
    return {os.path.relpath(os.path.join(p, f), d): open(os.path.join(p, f), "rb").read()
            for p, _, fs in os.walk(d) for f in fs} if os.path.isdir(d) else {}

bad = 0
with tempfile.TemporaryDirectory() as t:
    for name, (script, text, files) in zips.items():
        with zipfile.ZipFile(f"{t}/{name}.zip", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(script, text)
            for n, d in files.items():
                z.writestr(n, d)
        res = []
        for cmd in ([sys.executable, root + "/abandoned/python/kernel_flash.py"], [tool, "kernel-flash"]):
            os.makedirs("/mnt/cust/roms/test1"); os.makedirs("/mnt/cust/multiboot")
            for n, d in (("boot.img", BOOT), ("vendor_boot.img", VB), ("dtbo.img", DTBO)):
                open("/mnt/cust/roms/test1/" + n, "wb").write(d)
            open("/mnt/cust/multiboot/boot.cfg", "w").write(CFG)
            p = subprocess.run(cmd + ["--yes", f"{t}/{name}.zip", f"{t}/work", "imgtool", "lpunpack", "lpmake"],
                               env=env, capture_output=True)
            assert b"panicked" not in p.stderr, p.stderr
            res.append((p.returncode == 0, tree_of("/mnt/cust"), tree_of("/sdcard"), p.stdout, p.stderr))
            shutil.rmtree("/mnt/cust"); shutil.rmtree("/sdcard", ignore_errors=True)
        a, b = res
        same = a[:3] == b[:3] and (not a[0] or a[3] == b[3])
        bad += not same
        print(f"{name:10} {'flashed' if a[0] else 'refused':8} {'same' if same else 'DIFFERS'}")
        if not same:
            print(a[0], a[3][-600:], a[4][-300:], "\n", b[0], b[3][-600:], b[4][-300:])
shutil.rmtree(bin_)
sys.exit(bad)
