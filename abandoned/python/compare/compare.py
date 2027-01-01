#!/usr/bin/env python3
"""Same input to the Python and to skytool: the outputs must be identical. usage: compare.py SKYTOOL"""
import os, random, struct, subprocess, sys, tempfile
tool = os.path.abspath(sys.argv[1])
py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "abandoned", "python")
pad = lambda b: b + bytes(-len(b) % 4096)
key = b"androidboot.init_fatal_reboot_target=recovery"
random.seed(1)
with tempfile.TemporaryDirectory() as t:
    os.chdir(t)
    for case, end in enumerate((b"\n", b"\r\n", b"\r", b"\n", b"\n")):
        config = end.join([b"a=1", b"  " + key, b"b=2"] if case < 4 else [b"a=1"]) + (end if case != 3 else b"")
        ramdisk, dtb, table = (random.randbytes(random.randint(1, 9000)) for _ in range(3))
        head = bytearray(4096)
        head[:8] = b"VNDRBOOT"
        struct.pack_into("<II", head, 8, 4, 4096)
        struct.pack_into("<I", head, 24, len(ramdisk))
        struct.pack_into("<II", head, 2096, 2128, len(dtb))
        struct.pack_into("<I", head, 2112, len(table))
        struct.pack_into("<I", head, 2124, len(config))
        vendor = bytes(head) + pad(ramdisk) + pad(dtb) + pad(table) + pad(config)
        boot = bytearray(4096)
        boot[:8] = b"ANDROID!"
        kernel, ram = random.randbytes(5001 + case), random.randbytes(3002 + case)
        struct.pack_into("<II", boot, 8, len(kernel), len(ram))
        open("vb", "wb").write(vendor)
        open("boot", "wb").write(bytes(boot) + pad(kernel) + ram)
        for f in ("out.py", "out.rs"):
            if os.path.exists(f):
                os.remove(f)
        subprocess.run([sys.executable, py + "/strip_bootconfig.py", "vb", "out.py"], check=True)
        subprocess.run([tool, "strip-bootconfig", "vb", "out.rs"], check=True)
        assert open("out.py", "rb").read() == open("out.rs", "rb").read(), "strip case %d" % case
        a = subprocess.check_output([sys.executable, py + "/sums.py", "boot", "vb"])
        assert a == subprocess.check_output([tool, "sums", "boot", "vb"]), "sums case %d" % case
sys.path.insert(0, py)
from patch_ramdisk import lz4_pack
def entry(name, data):
    f = [1, 0o100644, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0]
    head = b"070701" + b"".join(b"%08x" % v for v in f) + name + b"\0"
    return head + bytes(-len(head) % 4) + data + bytes(-len(data) % 4)
with tempfile.TemporaryDirectory() as t:
    os.chdir(t)
    for case, end in enumerate((b"\n", b"\r\n")):
        prop = end.join([b"a=1", b"ro.gsid.image_running=0", b"", b"b=2"])
        noise = random.randbytes(70000) + b"ab" * 5000000
        cpio = entry(b"init", b"old") + entry(b"system/etc/ramdisk/build.prop", prop) + entry(b"x", noise)
        ram = lz4_pack(cpio + bytes(512))
        head = bytearray(4096)
        head[:8] = b"ANDROID!"
        struct.pack_into("<II", head, 8, 100, len(ram))
        struct.pack_into("<I", head, 40, 4)
        open("boot", "wb").write(bytes(head) + pad(b"k" * 100) + pad(ram) + bytes(1 << 20))
        init = bytearray(b"\x7fELF" + bytes(60) + b"sky: device setup failed")
        init[18] = 183
        open("init", "wb").write(init)
        for f in ("out.py", "out.rs"):
            if os.path.exists(f):
                os.remove(f)
        subprocess.run([sys.executable, py + "/patch_ramdisk.py", "boot", "init", "out.py"], check=True)
        subprocess.run([tool, "patch-ramdisk", "boot", "init", "out.rs"], check=True)
        assert open("out.py", "rb").read() == open("out.rs", "rb").read(), "ramdisk case %d" % case
        assert subprocess.run([tool, "check", "out.rs"]).returncode == 0, "check refused a good image"
        assert subprocess.run([tool, "check", "boot"]).returncode != 0, "check took an unpatched image"
print("skytool matches the Python")
