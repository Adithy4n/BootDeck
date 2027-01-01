#!/usr/bin/env python3
"""tools/vendor_log.py with a fake super and fake getprop, imgtool, device-mapper, mount and magiskpolicy."""
import hashlib, os, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAMES = ["vendor_a", "system_a", "system_ext_a", "product_a", "odm_a"]
POL = "etc/selinux/precompiled_sepolicy"

CTX = b"/vendor(/.*)?  u:object_r:vendor_file:s0\n"
MISC = b"/dev/block/mapper/misc u:object_r:misc_block_device:s0\n"

def fake_super(path, broken=False):
    parts = b"".join(struct.pack("<36s4I", n.encode(), 1, i, 1, 0) for i, n in enumerate(NAMES))
    exts = b"".join(struct.pack("<QIQI", 8, 0, 2048 + i * 8, 0) for i in range(len(NAMES)))
    tables = parts + exts
    head = struct.pack("<IHHI32xI32s", 0x414C5030, 10, 0, 128, len(tables), hashlib.sha256(tables).digest())
    head += struct.pack("<12I", 0, len(NAMES), 52, len(parts), len(NAMES), 24, 0, 0, 0, 0, 0, 0)
    data = bytearray(16384)
    data[4096:4100] = struct.pack("<I", 0x616C4467)
    data[12288:12288 + len(head)] = head
    data[12416:12416 + len(tables)] = tables
    if broken:
        data[12420] ^= 1
    open(path, "wb").write(data)

def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(data)

def tool(name):
    """skytool's command for the old script name."""
    return [os.environ["SKYTOOL"], name[:-3].replace("_", "-")]

def case(odm=False, plat=b"aa", broken=False, tool_fails=False, device="sky", real=False):
    t = tempfile.mkdtemp()
    parts, bin_ = t + "/parts", t + "/bin"
    os.makedirs(bin_)
    for n in NAMES:
        os.makedirs(parts + "/" + n)
    put(parts + "/vendor_a/" + POL, b"POLICY" * 10)
    put(parts + "/vendor_a/" + POL + ".plat_sepolicy_and_mapping.sha256", b"aa\n")
    put(parts + "/system_a/system/etc/selinux/plat_sepolicy_and_mapping.sha256", plat + b"\n")
    if odm:
        put(parts + "/odm_a/" + POL, b"ODMPOL" * 10)
        put(parts + "/odm_a/" + POL + ".plat_sepolicy_and_mapping.sha256", b"aa\n")
    put(parts + "/vendor_a/etc/selinux/vendor_file_contexts", CTX)
    put(parts + "/vendor_a/etc/fstab.qcom", b"/dev/block/%s /data f2fs a b\n" %
        (b"by-name/userdata" if real else b"mapper/userdata_sky"))
    fake_super(t + "/super", broken)
    offsets = " ".join("%d) n=%s;;" % ((2048 + i * 8) * 512, n) for i, n in enumerate(NAMES))
    scripts = {
        "getprop": 'case $1 in ro.product.device) echo %s;; esac' % device,
        "imgtool": 'echo "$*" >> %s/calls; [ "$1" != map ] || echo %s/super' % (t, t),
        "dm": '[ "$1" = create ] || exit 0\ncase $4 in %s esac\necho %s/$n' % (offsets, parts),
        "mount": '[ -z "$BADMOUNT" ] || { echo "mount: I/O error" >&2; exit 1; }\ncase "$EROFSODM $2 $5" in "1 ext4 "*/odm_a) echo "mount: wrong fs type" >&2; exit 1;; esac\nfor a; do s=$d; d=$a; done; cp -a "$s/." "$d/"; echo "$s" > "$d.src"',
        "umount": 's=$(cat "$1.src"); rm -rf "$s"; cp -a "$1" "$s"; rm -rf "$1" "$1.src"; mkdir "$1"',
        "magiskpolicy": "exit 1" if tool_fails else '{ cat "$2"; echo PERMISSIVE; } > "$4"',
    }
    for name, body in scripts.items():
        put(bin_ + "/" + name, ("#!/bin/sh\n" + body + "\n").encode())
        os.chmod(bin_ + "/" + name, 0o755)
    env = dict(os.environ, SKY_DM=bin_ + "/dm", SKY_PATH=bin_ + ":/usr/bin:/bin", WORK=t + "/work")
    def go(*extra):
        return subprocess.run([*tool("vendor_log.py"), bin_ + "/imgtool", *extra],
                              env=env, capture_output=True, text=True)
    return t, go, parts + "/vendor_a/" + POL

def main():
    t, go, pol = case()
    r = go()
    assert r.returncode == 0, r.stderr + r.stdout
    assert open(pol, "rb").read() == b"POLICY" * 10 + b"PERMISSIVE\n"
    ctx = t + "/parts/vendor_a/etc/selinux/vendor_file_contexts"
    assert open(ctx, "rb").read() == CTX + MISC
    assert go().returncode == 0 and open(pol, "rb").read().count(b"PERMISSIVE") == 1
    assert open(ctx, "rb").read() == CTX + MISC
    r = go("--undo")
    assert r.returncode == 0, r.stderr
    assert open(pol, "rb").read() == b"POLICY" * 10 and not os.path.exists(pol + ".sky_orig")
    assert open(ctx, "rb").read() == CTX
    assert not os.path.exists(t + "/work") and go("--undo").returncode != 0
    shutil.rmtree(t)
    t, go, pol = case(odm=True)
    odm_pol = t + "/parts/odm_a/" + POL
    r = go()
    assert r.returncode == 0 and "odm_a" in r.stdout, r.stderr + r.stdout
    assert open(odm_pol, "rb").read().endswith(b"PERMISSIVE\n") and open(pol, "rb").read() == b"POLICY" * 10
    r = go("--undo")
    assert r.returncode == 0 and open(odm_pol, "rb").read() == b"ODMPOL" * 10, r.stderr
    shutil.rmtree(t)
    for kw in ({"plat": b"bb"}, {"broken": True}, {"tool_fails": True}, {"device": "other"}, {"real": True}):
        t, go, pol = case(**kw)
        r = go()
        assert r.returncode != 0 and "STOP" in r.stderr, (kw, r.stdout, r.stderr)
        assert "could not unmount" not in r.stderr, kw
        assert open(pol, "rb").read() == b"POLICY" * 10, kw
        assert not os.path.exists(t + "/work"), kw
        if os.path.exists(t + "/calls"):
            assert open(t + "/calls").read().splitlines()[-1] == "unmap-image super", kw
        shutil.rmtree(t)
    os.environ["BADMOUNT"] = "1"
    t, go, pol = case()
    r = go()
    del os.environ["BADMOUNT"]
    assert r.returncode != 0 and "I/O error" in r.stderr and not os.path.exists(t + "/work"), r.stderr
    shutil.rmtree(t)
    # erofs odm: read by the checks, but a policy inside it is never written
    os.environ["EROFSODM"] = "1"
    t, go, pol = case()
    r = go()
    assert r.returncode == 0 and "vendor_a" in r.stdout, r.stderr + r.stdout
    shutil.rmtree(t)
    t, go, pol = case(odm=True)
    r = go()
    assert r.returncode != 0 and "odm_a is not writable ext4" in r.stderr, r.stderr + r.stdout
    assert open(t + "/parts/odm_a/" + POL, "rb").read() == b"ODMPOL" * 10
    assert open(pol, "rb").read() == b"POLICY" * 10 and not os.path.exists(t + "/work")
    assert open(t + "/parts/vendor_a/etc/selinux/vendor_file_contexts", "rb").read() == CTX
    del os.environ["EROFSODM"]
    shutil.rmtree(t)
    # --label-only: enforcing boot, erofs odm and no magiskpolicy needed
    os.environ["EROFSODM"] = "1"
    t, go, pol = case(odm=True, tool_fails=True)
    ctx = t + "/parts/vendor_a/etc/selinux/vendor_file_contexts"
    r = go("--label-only")
    assert r.returncode == 0, r.stderr + r.stdout
    assert open(ctx, "rb").read() == CTX + MISC and open(pol, "rb").read() == b"POLICY" * 10
    assert open(t + "/parts/odm_a/" + POL, "rb").read() == b"ODMPOL" * 10
    assert not os.path.exists(t + "/work")
    r = go("--label-only", "--undo")
    assert r.returncode == 0 and open(ctx, "rb").read() == CTX, r.stderr
    del os.environ["EROFSODM"]
    shutil.rmtree(t)
    t, go, pol = case(real=True)
    r = go("--label-only")
    assert r.returncode != 0 and "REAL" in r.stderr, r.stderr
    assert open(t + "/parts/vendor_a/etc/selinux/vendor_file_contexts", "rb").read() == CTX
    shutil.rmtree(t)
    print("vendor log: ok")

if __name__ == "__main__":
    main()
