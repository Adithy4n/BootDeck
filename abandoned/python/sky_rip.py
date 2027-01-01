#!/usr/bin/env python3
"""Root, on the phone: write a FULL OTA's dynamic partitions into the test super.
usage: sky_rip.py OTA.zip WORKDIR RIPPER IMGTOOL
boot, vendor_boot and dtbo are left in WORKDIR/img for patching. Nothing real is written."""
import hashlib, os, struct, subprocess, sys, zipfile

DYNAMIC = ("system", "system_ext", "product", "vendor", "vendor_dlkm", "system_dlkm", "odm", "odm_dlkm")
MIB = 1 << 20

def fields(data):
    """(number, value) pairs of one protobuf message."""
    i = 0
    def varint():
        nonlocal i
        value = shift = 0
        while True:
            byte = data[i]
            i += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value
    while i < len(data):
        key = varint()
        kind = key & 7
        if kind == 0:
            yield key >> 3, varint()
        elif kind == 2:
            n = varint()
            yield key >> 3, data[i:i + n]
            i += n
        elif kind in (1, 5):
            i += 8 if kind == 1 else 4
        else:
            raise ValueError("bad manifest")

def manifest(stream):
    head = stream.read(24)
    if head[:4] != b"CrAU" or struct.unpack_from(">Q", head, 4)[0] != 2:
        raise ValueError("not a payload.bin")
    return stream.read(struct.unpack_from(">Q", head, 12)[0])

def sizes(data):
    out = {}
    for number, value in fields(data):
        if number == 13:
            part = dict(fields(value))
            out[part[1].decode()] = dict(fields(part[7]))[1]
    return out

def unknown(data):
    """Dynamic partitions the OTA lists that this tool would skip."""
    names = []
    for number, meta in fields(data):
        if number == 15:
            for n, group in fields(meta):
                if n == 1:
                    names += [v.decode() for k, v in fields(group) if k == 3]
    return sorted(set(names) - set(DYNAMIC))

def layout(parts, vendor_size):
    """imgtool layout arguments and the test super size in MiB."""
    want = {n: (vendor_size if n == "vendor" else parts[n]) for n in DYNAMIC if n in parts}
    if not {"system", "vendor"} <= set(want):
        raise ValueError("the OTA has no system or vendor: not a full OTA")
    want = {n: (s + MIB - 1) // MIB * MIB for n, s in want.items()}
    return ["%s_a=%d" % kv for kv in want.items()], sum(want.values()) // MIB + 16

def ext4_size(root):
    """Bytes of ext4 for a copy of root. Not du: compressed erofs can report the compressed size."""
    seen, total = set(), 0
    for folder, dirs, files in os.walk(root, onerror=_fail):
        for name in ["."] + dirs + files:
            st = os.lstat(os.path.join(folder, name))
            if st.st_ino not in seen:       # hard links are copied once
                seen.add(st.st_ino)
                total += (st.st_size + 4095) // 4096 * 4096 + 4096   # data, plus a block for labels
    return total + total // 10 + 128 * MIB   # inode tables, journal and free space

def _fail(error):
    raise error

def run(*cmd, **kw):
    print("+", *cmd, flush=True)
    return subprocess.run(cmd, check=True, **kw)

def check_props(guard, dev):
    mnt = "/mnt/sky_props"
    os.makedirs(mnt, exist_ok=True)
    if subprocess.run(["mount", "-t", "erofs", "-o", "ro", dev, mnt]).returncode:
        run("mount", "-t", "ext4", "-o", "ro,noload", dev, mnt)
    try:
        run(sys.executable, guard, "check", mnt)
    finally:
        run("umount", mnt)

def main(ota, work, ripper, imgtool):
    if subprocess.check_output(["getprop", "ro.product.device"]).strip() != b"sky":
        sys.exit("STOP: this phone is not sky")
    here = os.path.dirname(os.path.abspath(__file__))
    with zipfile.ZipFile(ota) as z, z.open("payload.bin") as f:
        data = manifest(f)
    parts = sizes(data)
    skipped = unknown(data)
    if skipped:     # before anything is deleted
        sys.exit("STOP: the OTA has dynamic partitions this tool does not know: " + ", ".join(skipped))
    img, empty = os.path.join(work, "img"), os.path.join(work, "empty")
    space = os.path.join(here, "space.sh")
    # a new install always wipes the old test super
    os.makedirs("/data/gsi/test/rom", exist_ok=True)
    os.makedirs("/metadata/gsi/test/rom", exist_ok=True)
    subprocess.run([imgtool, "unmap"])
    subprocess.run([imgtool, "delete", "super"], capture_output=True)
    # the app has already extracted the boot files (SKY_HAVE_BOOT); by hand, take them too
    wanted = ("vendor",) if os.environ.get("SKY_HAVE_BOOT") else ("vendor", "boot", "vendor_boot", "dtbo")
    files = [n for n in wanted if n in parts]
    run("sh", space, str((sum(parts[n] for n in files) + MIB - 1) // MIB))
    os.makedirs(img)    # both must be new
    os.makedirs(empty)
    base = [ripper, "--aera", "--strict", "-t", str(os.cpu_count())]
    run(*base, "-o", img, "-p", ",".join(files), ota)
    vendor = os.path.join(img, "vendor.img")
    mnt = "/mnt/sky_size"
    os.makedirs(mnt, exist_ok=True)
    if subprocess.run(["mount", "-t", "erofs", "-o", "ro,loop", vendor, mnt]).returncode:
        run("mount", "-t", "ext4", "-o", "ro,loop,noload", vendor, mnt)
    try:
        vendor_size = ext4_size(mnt)
    finally:
        run("umount", mnt)
    specs, super_mb = layout(parts, vendor_size)
    run("sh", space, str(super_mb))
    run(imgtool, "create", "super", str(super_mb))
    fds = []
    safe = False
    try:
        run(imgtool, "layout", *specs)
        direct = [n for n in DYNAMIC if n in parts and n != "vendor"]
        fds = [os.open("/dev/block/mapper/sky_%s_a" % n, os.O_RDWR) for n in direct]
        cmd = base + ["-o", empty, "-p", ",".join(direct), "--aera-manifest", hashlib.sha256(data).hexdigest()]
        for fd in fds:
            cmd += ["--aera-block-fd", str(fd)]
        run(*cmd, ota, pass_fds=fds)
        run("sh", os.path.join(here, "vendor_ext4.sh"), vendor, sys.executable)
        for n in direct:    # vendor is fixed above; the others may not turn key deletion on
            check_props(os.path.join(here, "prop_guard.py"), "/dev/block/mapper/sky_%s_a" % n)
        safe = True
    finally:
        for fd in fds:
            os.close(fd)
        run(imgtool, "unmap")
        if not safe:        # an unchecked or unsafe super must not stay bootable
            run(imgtool, "delete", "super")
    print("super written. Patch boot and vendor_boot in", img, "before any boot.")

if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
