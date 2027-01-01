"""tools/sky_rip.py parsing and sizing with a hand-made payload. Nothing is written."""
import os, tempfile
import io, pathlib, struct, sys
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import sky_rip as s

def vint(v):
    out = bytearray()
    while v > 127:
        out.append(v & 127 | 128)
        v >>= 7
    return bytes(out + bytes([v]))

def blob(n, b):
    return vint(n << 3 | 2) + vint(len(b)) + b

def part(name, size):
    return blob(13, blob(1, name.encode()) + blob(7, vint(1 << 3) + vint(size)))

m = vint(3 << 3) + vint(4096) + part("system", 3 << 20) + part("vendor", 100) + part("boot", 5)
head = b"CrAU" + struct.pack(">QQI", 2, len(m), 0)
assert s.manifest(io.BytesIO(head + m)) == m
assert s.sizes(m) == {"system": 3 << 20, "vendor": 100, "boot": 5}
assert s.layout(s.sizes(m), (2 << 20) + 1) == (["system_a=3145728", "vendor_a=3145728"], 22)
with tempfile.TemporaryDirectory() as d:
    os.mkdir(os.path.join(d, "lib"))
    with open(os.path.join(d, "lib", "a"), "wb") as f:
        f.truncate(300 << 20)       # sparse: takes no blocks, as du sees compressed files
    os.link(os.path.join(d, "lib", "a"), os.path.join(d, "b"))
    n = s.ext4_size(d)
    assert (300 << 20) * 11 // 10 + (128 << 20) <= n < 470 << 20, n
for bad in (lambda: s.manifest(io.BytesIO(b"PK" + bytes(30))), lambda: s.layout({"boot": 1}, 1)):
    try:
        bad()
    except ValueError:
        continue
    raise AssertionError("accepted bad input")
def meta(names):
    return blob(15, blob(1, blob(1, b"g") + b"".join(blob(3, n.encode()) for n in names)))

assert s.unknown(meta(["system", "vendor"])) == []
assert s.unknown(meta(["system", "mi_ext"])) == ["mi_ext"]

import os, shutil, tempfile
import vendor_fix as v
with tempfile.TemporaryDirectory() as d:
    src, dst = os.path.join(d, "src"), os.path.join(d, "dst")
    os.makedirs(src + "/etc")
    open(src + "/etc/fstab.qcom", "w").write(
        "/dev/block/by-name/userdata /data f2fs noatime formattable\n"
        "/dev/block/by-name/metadata /metadata ext4 ro formattable\n"
        "/dev/block/by-name/misc /misc emmc defaults defaults\n"
        "system /system erofs ro wait,avb=vbmeta_system,logical\n")
    open(src + "/etc/fstab.zram", "w").write("/dev/block/zram0 none swap defaults zramsize=1\n")
    shutil.copytree(src, dst)
    os.chmod(dst, 0o700)        # as on the phone: the top directory differs after the copy
    v.restore(src, dst)
    v.check(src, dst)
    assert v.patch(dst) == ["fstab.qcom"]
    out = open(dst + "/etc/fstab.qcom").read()
    assert "avb" not in out and "/dev/block/mapper/userdata_sky /data " in out
    os.chmod(dst + "/etc/fstab.zram", 0o600)
    try:
        v.check(src, dst)
    except ValueError:
        pass
    else:
        raise AssertionError("mode change accepted")
from types import SimpleNamespace as NS
real = os.lstat
try:    # an image can hold a 0644 symlink; the copy of it is always 0777
    modes = []
    for mode in (0o120644, 0o120777):
        os.lstat = lambda p, m=mode: NS(st_mode=m, st_uid=0, st_gid=0)
        modes.append(v.meta(".")[0])
    assert modes[0] == modes[1]
finally:
    os.lstat = real
from prop_guard import guard, PROP
def refused(top, **kw):
    try:
        guard(top, **kw)
    except ValueError:
        return True
    return False

with tempfile.TemporaryDirectory() as d:
    p, name = os.path.join(d, "build.prop"), PROP.decode()
    open(p, "w").write("a=1\n%s=true\nb=2\n" % name)
    assert refused(d)
    guard(d, fix=True)
    assert open(p).read() == "a=1\n%s=false\nb=2\n" % name
    assert not refused(d)
    open(p, "w").write("%s?=1\n" % name)
    assert refused(d)
    open(p, "w").write("# %s=true\n" % name)
    assert not refused(d)
    os.symlink("/nonexistent", os.path.join(d, "x.prop"))    # not followed
    assert not refused(d)
    open(os.path.join(d, "a.rc"), "w").write("    setprop %s true\n" % name)
    assert refused(d, fix=True)
print("rip: ok")
