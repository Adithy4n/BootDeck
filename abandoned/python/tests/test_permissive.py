#!/usr/bin/env python3
"""tools/permissive.py with a fake cust, test super, getprop, imgtool, device-mapper and mount."""
import os, shutil, struct, subprocess, sys

sys.dont_write_bytecode = True
from test_vendor_log import HERE, case, put, tool
sys.path.insert(0, HERE + "/abandoned/python")
sys.path.insert(0, HERE + "/abandoned/python")
import permissive, strip_bootconfig, sums

def vendor_boot(bc):
    h = bytearray(4096)
    h[:8] = b"VNDRBOOT"
    for off, val in ((8, 4), (12, 4096), (24, 5000), (2096, 2128), (2100, 100), (2112, 108), (2124, len(bc))):
        struct.pack_into("<I", h, off, val)
    pad = lambda d: d + bytes(-len(d) % 4096)
    return bytes(h) + pad(b"R" * 5000) + pad(b"D" * 100) + pad(b"T" * 108) + pad(bc)

def config(img):
    return img[20480:20480 + struct.unpack_from("<I", img, 2124)[0]]

def run(kind="userdebug", bc=b"androidboot.hardware=qcom\n", image=None):
    t, _, _ = case()
    put(t + "/parts/system_a/system/build.prop", b"ro.system.build.type=%s\n" % kind.encode())
    img = vendor_boot(bc) if image is None else image
    path = t + "/custdev/roms/test1/vendor_boot.img"
    put(path, img)
    env = dict(os.environ, SKY_DM=t + "/bin/dm", SKY_PATH=t + "/bin:/usr/bin:/bin", WORK=t + "/work",
               SKY_CUST=t + "/cust", SKY_CUST_DEV=t + "/custdev")
    def go(*extra):
        return subprocess.run([*tool("permissive.py"), t + "/bin/imgtool", *extra],
                              env=env, capture_output=True, text=True)
    return t, go, path, img

read = lambda p: open(p, "rb").read()
for kind in ("userdebug", "eng"):
    t, go, path, img = run(kind)
    r = go()
    assert r.returncode == 0, r.stderr + r.stdout
    new = read(path)
    assert config(new) == b"androidboot.hardware=qcom\n" + permissive.LINE and new[4096:20480] == img[4096:20480]
    boot = b"ANDROID!" + bytes(8192)
    assert sums.parts(boot, new)[1] == sums.parts(boot, img)[1]
    assert go().returncode == 0 and read(path) == new and not os.path.exists(path + ".new")
    assert go("--undo").returncode == 0 and read(path) == img
    assert not os.path.exists(t + "/work")
    shutil.rmtree(t)
for kw in ({"kind": "user"}, {"bc": b"androidboot.selinux=enforcing\n"}, {"image": b"junk" * 2000},
           {"image": vendor_boot(b"a=b\n")[:20481]}, {"bc": b"a=b\n" * 4096}):
    t, go, path, img = run(**kw)
    r = go()
    assert r.returncode != 0 and "STOP" in r.stderr, (kw, r.stdout, r.stderr)
    assert read(path) == img and not os.path.exists(path + ".new") and not os.path.exists(t + "/work"), kw
    shutil.rmtree(t)
print("permissive: ok")
