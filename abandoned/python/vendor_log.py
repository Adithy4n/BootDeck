#!/usr/bin/env python3
"""Root, from the MAIN ROM: python3 vendor_log.py IMGTOOL [--label-only] [--undo]
Makes the `kernel` SELinux domain permissive in the TEST ROM's vendor policy, so the debug init's
logger keeps writing after SELinux is enforced. Also labels the dummy misc as misc_block_device, or the
boot HAL cannot open it and vold waits for that HAL for ever. Only the test super is written. The original
policy is kept in vendor (etc/sky_orig_policy_*) and --undo restores both. Needs Magisk.
--label-only: for an ENFORCING boot. Only the misc label in vendor; no policy is read or changed."""
import hashlib, os, shutil, struct, subprocess, sys

sys.dont_write_bytecode = True

POLICY = "etc/selinux/precompiled_sepolicy"
ENV = dict(os.environ, PATH=os.environ.get("SKY_PATH", "/system/bin:" + os.environ.get("PATH", "")))
WORK = os.environ.get("WORK", "/data/local/tmp/sky_vlog")

HERE = os.path.dirname(os.path.abspath(__file__))
# Loop devices give I/O errors on sky, so partitions are mapped with device-mapper.
DM = [os.environ["SKY_DM"]] if "SKY_DM" in os.environ else [sys.executable, os.path.join(HERE, "sky_dm.py")]
CONTEXTS = "etc/selinux/vendor_file_contexts"
MISC = b"/dev/block/mapper/misc u:object_r:misc_block_device:s0\n"
PARTS = ("odm_a", "vendor_a", "system_a", "system_ext_a", "product_a")

class Stop(Exception):
    pass

def run(*cmd):
    p = subprocess.run(cmd, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode:
        raise Stop("%s failed: %s" % (os.path.basename(cmd[0]), (p.stderr or p.stdout).strip()[-400:]))
    return p.stdout.strip()

def partitions(dev):
    """name -> (offset, size) in bytes, from the super's primary metadata, slot 0."""
    with open(dev, "rb") as f:
        f.seek(4096)
        if struct.unpack("<I", f.read(4))[0] != 0x616C4467:
            raise Stop("the test super has no partition table")
        f.seek(12288)
        head = f.read(128)
        magic, _, _, hsize = struct.unpack_from("<IHHI", head)
        tsize = struct.unpack_from("<I", head, 44)[0]
        if magic != 0x414C5030 or not 128 <= hsize <= 4096 or tsize > 1 << 20:
            raise Stop("bad partition table header")
        f.seek(12288 + hsize)
        tables = f.read(tsize)
    if hashlib.sha256(tables).digest() != head[48:80]:
        raise Stop("partition table checksum is wrong")
    po, pn, ps, eo, en, es = struct.unpack_from("<6I", head, 80)
    out = {}
    for i in range(pn):
        name, _, first, count, _ = struct.unpack_from("<36s4I", tables, po + i * ps)
        name = name.rstrip(b"\0").decode()
        ext = [struct.unpack_from("<QIQ", tables, eo + (first + k) * es) for k in range(count)]
        # None: not one linear piece, which is all a loop device can show
        out[name] = (ext[0][2] * 512, ext[0][0] * 512) if len(ext) == 1 and ext[0][1] == 0 else None
    return out

class Mounts:
    def __init__(self, dev, table):
        self.dev, self.table, self.done = dev, table, []

    def add(self, name, write=False):
        if not self.table.get(name):
            raise Stop("no usable partition %s in the test super" % name)
        off, size = self.table[name]
        where = os.path.join(WORK, name)
        os.makedirs(where)
        node = run(*DM, "create", "sky_vlog_" + name, self.dev, str(off), str(size), *([] if write else ["ro"]))
        self.done.append([name, where, False])
        try:
            run("mount", "-t", "ext4", "-o", "rw" if write else "ro", node, where)
        except Stop as e:
            if write:
                raise Stop("%s is not writable ext4, so nothing in it was changed. %s" % (name, e))
            run("mount", "-t", "erofs", "-o", "ro", node, where)     # Android 17 odm is erofs
        self.done[-1][2] = True
        return where

    def close(self):
        ok = True
        for name, where, mounted in reversed(self.done):
            try:
                if mounted:
                    run("umount", where)
                run(*DM, "remove", "sky_vlog_" + name)
                os.rmdir(where)
            except (Stop, OSError) as e:
                ok = False
                print("WARNING:", e, "(reboot the phone)")
        return ok

def read(path):
    with open(path, "rb") as f:
        return f.read()

def check_used(mounts, vendor):
    """The partition whose precompiled policy init will use: odm's if it has one, else vendor's.
    It is used only if the checksums beside it match the system's."""
    target, where = "vendor_a", vendor
    if "odm_a" in mounts.table:
        odm = mounts.add("odm_a")
        if os.path.exists(os.path.join(odm, POLICY)):
            target, where = "odm_a", odm
    if not os.path.exists(os.path.join(where, POLICY)):
        raise Stop("there is no precompiled policy. Nothing changed.")
    roots = {"plat": ("system_a", "system/etc/selinux"), "system_ext": ("system_ext_a", "etc/selinux"),
             "product": ("product_a", "etc/selinux")}
    checked = []
    for kind, (part, folder) in roots.items():
        mine = os.path.join(where, "%s.%s_sepolicy_and_mapping.sha256" % (POLICY, kind))
        if not os.path.exists(mine):
            continue
        theirs = os.path.join(mounts.add(part), folder, "%s_sepolicy_and_mapping.sha256" % kind)
        if not os.path.exists(theirs) or read(mine).strip() != read(theirs).strip():
            raise Stop("%s policy checksum differs: init would ignore the edit. Nothing changed." % kind)
        checked.append(kind)
    if "plat" not in checked:
        raise Stop("no plat checksum beside the policy: init would ignore the edit. Nothing changed.")
    return target

def check_fstab(vendor):
    """A boot that gets further must not reach the real partitions."""
    etc, data = os.path.join(vendor, "etc"), False
    for name in sorted(os.listdir(etc)):
        path = os.path.join(etc, name)
        if not name.startswith("fstab") or os.path.islink(path):
            continue
        for line in read(path).decode(errors="replace").splitlines():
            f = line.split()
            if len(f) < 2 or f[0].startswith("#") or f[1] not in ("/data", "/metadata", "/misc"):
                continue
            if "/by-name/" in f[0]:
                raise Stop("%s mounts the REAL %s. Do not boot the test ROM. Nothing changed." % (name, f[1]))
            data = data or f[1] == "/data"
    if not data:
        raise Stop("no vendor fstab with /data found. Nothing changed.")

def label_misc(vendor, undo):
    """ueventd prefers this exact link name over the dm-N pattern, which gives dm_device."""
    with open(os.path.join(vendor, CONTEXTS), "r+b") as f:     # same inode: the SELinux label stays
        old = f.read()
        new = old.replace(MISC, b"")
        if not undo:
            new += (b"" if new.endswith(b"\n") else b"\n") + MISC
        if new != old:
            f.seek(0)
            f.write(new)
            f.truncate()
            f.flush()
            os.fsync(f.fileno())

def find_magiskpolicy():
    for c in ("magiskpolicy", "/debug_ramdisk/magiskpolicy", "/sbin/magiskpolicy",
              "/data/adb/magisk/magiskpolicy"):
        found = shutil.which(c, path=ENV["PATH"])
        if found:
            return found
    raise Stop("magiskpolicy not found")

def label_only(dev, undo):
    mounts = Mounts(dev, partitions(dev))
    try:
        vendor = mounts.add("vendor_a", write=True)
        if not undo:
            check_fstab(vendor)
        if not os.path.isfile(os.path.join(vendor, CONTEXTS)):
            raise Stop("vendor has no file_contexts. Nothing changed.")
        label_misc(vendor, undo)
        os.sync()
    finally:
        mounts.close()

def main(imgtool, undo, only=False):
    if run("getprop", "ro.product.device") != "sky":
        raise Stop("this phone is not sky")
    if run("getprop", "ro.boot.sky_loader"):
        raise Stop("you are in the test boot; reboot to the main ROM")
    if not os.path.isfile(imgtool):
        raise Stop("imgtool not found: " + imgtool)
    tool = None if undo or only else find_magiskpolicy()
    if os.path.isdir(WORK):     # left by a stopped run: rmdir cannot remove anything in use
        try:
            for name in os.listdir(WORK):
                os.rmdir(os.path.join(WORK, name))
            os.rmdir(WORK)
        except OSError:
            raise Stop(WORK + " is in use; reboot the phone and run again")
    for part in PARTS:          # a mapping left by a stopped run would hold the super open
        run(*DM, "remove", "sky_vlog_" + part)
    run(imgtool, "unmap")
    dev = run(imgtool, "map", "super").splitlines()[-1]
    mounts = None
    try:
        os.makedirs(WORK)
        if only:
            label_only(dev, undo)
            print("OK. Misc label removed." if undo else "OK. Misc is labelled; SELinux policy not changed.")
            return
        mounts = Mounts(dev, partitions(dev))
        target = None
        if not undo:
            ro = Mounts(dev, mounts.table)
            stopped = True
            try:
                where = ro.add("vendor_a")
                check_fstab(where)
                target = check_used(ro, where)
                stopped = False
            finally:
                # never let a cleanup problem hide why a check stopped
                if not ro.close() and not stopped:
                    raise Stop("could not unmount after the check")
        vendor = mounts.add("vendor_a", write=True)
        # the backups are kept in vendor: it is our own filesystem and has free space
        backup = lambda part: os.path.join(vendor, "etc", "sky_orig_policy_" + part)
        if undo:
            target = next((t for t in ("odm_a", "vendor_a") if os.path.exists(backup(t))), None)
            if not target:
                raise Stop("there is nothing to undo")
        print("policy used by the test ROM: %s" % target)
        root = vendor if target == "vendor_a" else mounts.add(target, write=True)
        policy = os.path.join(root, POLICY)
        if not os.path.isfile(os.path.join(vendor, CONTEXTS)):
            raise Stop("vendor has no file_contexts. Nothing changed.")
        orig = backup(target)
        if undo:
            data = read(orig)
        else:
            if not os.path.exists(orig):
                shutil.copyfile(policy, orig + ".tmp")
                os.rename(orig + ".tmp", orig)
            new = os.path.join(WORK, "policy")
            run(tool, "--load", orig, "--save", new, "permissive kernel")
            data = read(new) if os.path.exists(new) else b""
            if len(data) < os.path.getsize(orig) // 2:
                raise Stop("magiskpolicy did not write a usable policy")
            os.remove(new)
        try:
            with open(policy, "r+b") as f:      # same inode: the SELinux label stays
                f.write(data)
                f.truncate()
                f.flush()
                os.fsync(f.fileno())
            if read(policy) != data:
                raise OSError("read back differs")
        except OSError as e:
            try:
                if read(policy) != read(orig):
                    shutil.copyfile(orig, policy)
            except OSError as again:
                raise Stop("writing failed (%s) and so did restoring (%s): use Flash ROM before booting rom" % (e, again))
            raise Stop("cannot write the policy in %s (%s); it is unchanged" % (target, e))
        label_misc(vendor, undo)
        if undo:
            os.remove(orig)
        os.sync()
    finally:
        if (mounts is None or mounts.close()) and os.path.isdir(WORK) and not os.listdir(WORK):
            os.rmdir(WORK)
        run(imgtool, "unmap-image", "super")
    print("OK. Original policy and labels restored." if undo else
          "OK. kernel is permissive and the dummy misc is labelled in the test vendor.")

if __name__ == "__main__":
    args = sys.argv[1:]
    only = "--label-only" in args
    args = [a for a in args if a != "--label-only"]
    if len(args) not in (1, 2) or args[1:] not in ([], ["--undo"]):
        sys.exit(__doc__)
    try:
        main(args[0], len(args) == 2, only)
    except (Stop, OSError, struct.error) as e:
        sys.exit("STOP: %s" % e)
