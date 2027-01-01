#!/usr/bin/env python3
"""Root, from the MAIN ROM: python3 permissive.py IMGTOOL [--undo]
Adds androidboot.selinux=permissive to the bootconfig of the TEST vendor_boot on cust, so the debug log
goes past SELinux load. Only a userdebug or eng ROM obeys it. No rebuild; boot.cfg sums do not cover the
bootconfig. The WHOLE test ROM runs permissive. "Flash ROM" removes the line. Needs vendor_log.py and sky_dm.py."""
import os, struct, sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vendor_log as v

LINE = b"androidboot.selinux=permissive\n"
KEY = b"androidboot.selinux"

def edit(img, undo):
    """vendor_boot v4 with the line added or removed."""
    if len(img) < 4096 or img[:8] != b"VNDRBOOT" or struct.unpack_from("<I", img, 8)[0] != 4:
        raise v.Stop("the file on cust is not a vendor_boot v4 image")
    u = lambda o: struct.unpack_from("<I", img, o)[0]
    page = u(12)
    if page != 4096:
        raise v.Stop("unexpected page size %d" % page)
    pad = lambda n: (n + page - 1) // page * page
    start = pad(u(2096)) + pad(u(24)) + pad(u(2100)) + pad(u(2112))
    size = u(2124)
    if start + size > len(img):
        raise v.Stop("vendor_boot on cust is truncated")
    lines = img[start:start + size].rstrip(b"\0").splitlines(True)
    lines = [l for l in lines if l.rstrip(b"\n") != LINE.rstrip(b"\n")]
    if any(l.split(b"=")[0].strip() == KEY for l in lines):
        raise v.Stop("the ROM's bootconfig already sets androidboot.selinux. Nothing changed.")
    new = b"".join(lines)
    if not undo:
        new += (b"" if not new or new.endswith(b"\n") else b"\n") + LINE
    if len(new) > 0x4000:
        raise v.Stop("the bootconfig would be too big for the loader")
    out = bytearray(img[:start]) + new.ljust(pad(len(new)), b"\0")
    struct.pack_into("<I", out, 2124, len(new))
    return bytes(out)

def build_type(imgtool):
    """ro.*.build.type of the test system image."""
    for part in v.PARTS:
        v.run(*v.DM, "remove", "sky_vlog_" + part)
    v.run(imgtool, "unmap")
    dev = v.run(imgtool, "map", "super").splitlines()[-1]
    mounts = None
    try:
        os.makedirs(v.WORK)
        mounts = v.Mounts(dev, v.partitions(dev))
        where = mounts.add("system_a")
        for line in v.read(os.path.join(where, "system/build.prop")).decode(errors="replace").splitlines():
            key, _, value = line.partition("=")
            if key in ("ro.system.build.type", "ro.build.type"):
                return value.strip()
        raise v.Stop("the test system has no build type. Nothing changed.")
    finally:
        if (mounts is None or mounts.close()) and os.path.isdir(v.WORK) and not os.listdir(v.WORK):
            os.rmdir(v.WORK)
        v.run(imgtool, "unmap-image", "super")

def main(imgtool, undo):
    if v.run("getprop", "ro.product.device") != "sky":
        raise v.Stop("this phone is not sky")
    if v.run("getprop", "ro.boot.sky_loader"):
        raise v.Stop("you are in the test boot; reboot to the main ROM")
    if not undo:
        if not os.path.isfile(imgtool):
            raise v.Stop("imgtool not found: " + imgtool)
        kind = build_type(imgtool)
        print("test ROM build type: " + kind)
        if kind not in ("userdebug", "eng"):
            raise v.Stop("a %s build ignores permissive. Nothing changed." % kind)
    cust = os.environ.get("SKY_CUST", "/mnt/cust")
    os.makedirs(cust, exist_ok=True)
    v.run("mount", "-t", "ext4", os.environ.get("SKY_CUST_DEV", "/dev/block/by-name/cust"), cust)
    try:
        path = os.path.join(cust, "roms/test1/vendor_boot.img")
        old = v.read(path)
        new = edit(old, undo)
        if new != old:
            tmp = path + ".new"
            try:
                with open(tmp, "wb") as f:
                    f.write(new)
                    f.flush()
                    os.fsync(f.fileno())
                if v.read(tmp) != new:
                    raise v.Stop("the copy on cust reads back different; the old file is kept")
                os.rename(tmp, path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        os.sync()
    finally:
        v.run("umount", cust)
    print("OK. Permissive line removed." if undo else "OK. The test ROM will boot with SELinux permissive.")

if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) not in (1, 2) or args[1:] not in ([], ["--undo"]):
        sys.exit(__doc__)
    try:
        main(args[0], len(args) == 2)
    except (v.Stop, OSError, struct.error) as e:
        sys.exit("STOP: %s" % e)
