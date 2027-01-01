#!/usr/bin/env python3
"""Check a copied vendor tree and patch its fstab. usage: vendor_fix.py SOURCE COPY"""
import glob, os, stat, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ramdisk"))
from sky_fstab import convert
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prop_guard import guard

if hasattr(os, "getxattr"):
    def xattr(path, name):
        try:
            return os.getxattr(path, name, follow_symlinks=False)
        except OSError:
            return None
else:       # a static Python has no ctypes, so this is only the fallback
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.lgetxattr.restype = ctypes.c_ssize_t

    def xattr(path, name):
        buf = ctypes.create_string_buffer(4096)
        n = libc.lgetxattr(os.fsencode(path), name, buf, len(buf))
        return buf.raw[:n] if n >= 0 else None

def meta(path):
    st = os.lstat(path)
    # Linux ignores a symlink's permission bits and cannot change them: the image may say 0644, a copy is 0777
    mode = stat.S_IFLNK if stat.S_ISLNK(st.st_mode) else st.st_mode
    return (mode, st.st_uid, st.st_gid,
            xattr(path, b"security.selinux"), xattr(path, b"security.capability"))

def pairs(src, dst):
    def fail(error):
        raise error
    yield src, dst      # the top directory itself: cp leaves mke2fs's owner and label on it
    for root, dirs, files in os.walk(src, onerror=fail):
        for name in dirs + files:
            a = os.path.join(root, name)
            yield a, os.path.join(dst, os.path.relpath(a, src))

def restore(src, dst):
    """Give every copied file the source's owner, mode, label and capability where cp did not."""
    for a, b in pairs(src, dst):
        want, have = meta(a), meta(b)
        if want == have:
            continue
        mode, uid, gid, label, cap = want
        os.chown(b, uid, gid, follow_symlinks=False)    # first: it clears suid and capability
        if not stat.S_ISLNK(mode):
            os.chmod(b, stat.S_IMODE(mode))
        for name, value in (("security.selinux", label), ("security.capability", cap)):
            if value is not None and meta(b)[3 if name == "security.selinux" else 4] != value:
                os.setxattr(b, name, value, follow_symlinks=False)

def check(src, dst):
    for a, b in pairs(src, dst):
        want, have = meta(a), meta(b)
        if want != have:
            raise ValueError("owner, mode, label or capability differs: %s (source %r, copy %r)"
                             % (os.path.relpath(a, src), want, have))

MISC = b"/dev/block/mapper/misc u:object_r:misc_block_device:s0\n"

def label_misc(dst):
    """Label the dummy misc, or the boot HAL cannot open it (same line as vendor_log.py --label-only)."""
    path = os.path.join(dst, "etc", "selinux", "vendor_file_contexts")
    if not os.path.isfile(path):
        print("WARNING: no vendor_file_contexts, misc is not labelled")
        return
    with open(path, "r+b") as f:    # same inode: label and owner stay
        old = f.read()
        if MISC in old:
            return
        f.write((b"" if not old or old.endswith(b"\n") else b"\n") + MISC)
    print("labelled misc")

def patch(dst):
    done = []
    for path in sorted(glob.glob(os.path.join(dst, "etc", "fstab*"))):
        if os.path.islink(path):
            continue
        with open(path) as f:
            text = f.read()
        if not any(l.split()[1:2] == ["/data"] for l in text.splitlines() if not l.startswith("#")):
            continue
        new = convert(text)
        with open(path, "w") as f:      # same inode: label and owner stay
            f.write(new)
        done.append(os.path.basename(path))
    if not done:
        raise ValueError("no vendor fstab with /data found")
    return done

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        restore(sys.argv[1], sys.argv[2])
        check(sys.argv[1], sys.argv[2])
        print("patched", *patch(sys.argv[2]))
        label_misc(sys.argv[2])
        guard(sys.argv[2], fix=True)
    except (OSError, ValueError) as e:
        sys.exit(f"STOP: {e}")
