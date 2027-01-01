#!/usr/bin/env python3
"""Root, from the MAIN ROM: flash a sky kernel zip onto the TEST ROM only.
usage: kernel_flash.py [--yes] ZIP [WORKDIR IMGTOOL LPUNPACK LPMAKE]
Writes only to the test ROM's files in cust and to the test super. The zip's anykernel.sh (or flash.sh)
is read as a list of commands and is never run. See docs/kernel-zip.md.
Command names and zip layout follow AnyKernel3 by osm0sis @ xda-developers
(https://github.com/osm0sis/AnyKernel3). No AnyKernel3 code is included."""
import os, re, shlex, shutil, struct, subprocess, sys, zipfile, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "ramdisk"))
import make_super
import rom_dtb
import strip_bootconfig
import sums
import patch_ramdisk
from patch_ramdisk import LZ4, lz4_pack, lz4_unpack

CUST = "/mnt/cust"
BACKUP = "/sdcard/Download/sky_kernel_backup"
PAGE = 4096
DLKM = ("vendor_dlkm", "system_dlkm")
SWITCHES = {"flash_kernel", "flash_dtbo", "flash_dlkm_ramdisk"} | {
    a + n for a in ("flash_", "remove_") for n in DLKM}
FILES = {"kernel_image": "kernel", "dtbo_image": "dtbo.img", "dlkm_ramdisk": "dlkm.cpio",
         "vendor_dlkm_image": "vendor_dlkm.img", "system_dlkm_image": "system_dlkm.img"}
IMAGES = ("boot.img", "vendor_boot.img", "dtbo.img")

def pad(n, a=PAGE):
    return (n + a - 1) // a * a

from trim_dt import trim_boot

def padded(data):
    return data + bytes(pad(len(data)) - len(data))

def need(ok, why):
    if not ok:
        raise ValueError(why)

def config(text):
    """flash.sh: "key = value" lines. "flash kernel" and "flash_kernel" are the same key."""
    cfg = dict(FILES, **{k: False for k in SWITCHES})
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        key, eq, value = line.partition("=")
        key = "_".join(key.lower().split())
        value = value.strip().strip("\"'")
        need(eq and key in cfg, "flash.sh: unknown line: " + line)
        if key in SWITCHES:
            need(value.lower() in ("true", "false"), "flash.sh: %s must be true or false" % key)
            cfg[key] = value.lower() == "true"
        else:
            need(value, "flash.sh: %s is empty" % key)
            cfg[key] = value
    for n in DLKM:
        need(not (cfg["flash_" + n] and cfg["remove_" + n]), "flash.sh: both flash and remove " + n)
    need(any(cfg[k] for k in SWITCHES), "flash.sh turns nothing on")
    return cfg

# ---- the command API (AnyKernel3 names) ----

KERNELS = ("Image", "Image.gz", "Image.lz4")
TARGETS = {"boot": "boot.img", "kernel": None, "vendor_boot": "vendor_boot.img", "dtb": "dtb",
           "dlkm": "dlkm.cpio", "dtbo": "dtbo.img", "vendor_dlkm": "vendor_dlkm.img",
           "system_dlkm": "system_dlkm.img"}
PARTITIONS = ("boot", "vendor_boot", "dtbo") + DLKM                 # for flash_generic
MARKERS = ("dump_boot", "split_boot", "unpack_ramdisk", "repack_ramdisk")
SETTINGS = ("block", "is_slot_device", "ramdisk_compression", "patch_vbmeta_flag", "no_block_display",
            "slot_select", "no_magisk_check", "no_vbmeta_partition_patch")

def properties(body):
    props = dict(l.strip().split("=", 1) for l in body.splitlines() if "=" in l)
    names = [v for k, v in props.items() if k.startswith("device.name") and v]
    need(props.get("do.devicecheck") != "1" or not names or "sky" in names,
         "anykernel.sh is for %s, not sky" % ", ".join(names))
    return props.get("kernel.string", "")

def anykernel(text, names):
    """(files {target: zip name}, removed partitions, messages). Any line not listed here is refused."""
    files, removed, messages = {}, [], []

    def add(target, name=None, optional=False):
        if name is None and target == "kernel":
            found = [n for n in KERNELS if n in names]
            need(len(found) < 2, "the zip has more than one kernel: " + ", ".join(found))
            name = found[0] if found else KERNELS[0]
        name = name or TARGETS[target]
        if optional and name not in names:
            return
        need(name in names, "the zip has no file " + name)
        need(files.get(target, name) == name, "two different files for " + target)
        files[target] = name

    text = text.replace("\r\n", "\n")
    title = re.search(r"^properties\(\)\s*\{\s*'(.*?)'\s*;?\s*\}", text, re.M | re.S)
    if title:
        messages.append(properties(title[1]))
        text = text[:title.start()] + "\n" * title[0].count("\n") + text[title.end():]
    # attributes() only sets ramdisk permissions, and no ramdisk files are added here
    text = re.sub(r"^attributes\(\)\s*\{.*?^\}[^\n]*", lambda m: "\n" * m[0].count("\n"), text, flags=re.M | re.S)

    for number, line in enumerate(text.split("\n"), 1):
        where = "anykernel.sh line %d: " % number
        lex = shlex.shlex(line, posix=True, punctuation_chars=";")
        lex.whitespace_split = True
        try:
            words = list(lex)
        except ValueError:
            raise ValueError(where + "unmatched quote") from None
        commands = [[]]
        for w in words:
            if w and set(w) == {";"}:
                commands.append([])
            else:
                commands[-1].append(w)
        for cmd in filter(None, commands):
            name, args = cmd[0], cmd[1:]
            if name in (".", "source") and args == ["tools/ak3-core.sh"]:
                continue
            if "=" in name and name.split("=")[0].lower() in SETTINGS and not args:
                continue                        # real partition settings: never used here
            if name in MARKERS and not args:
                continue
            if name == "ui_print":
                messages.extend(args)
            elif name == "abort":
                raise ValueError("the zip aborted: " + " ".join(args))
            elif name == "flash_boot" and not args:
                add("kernel")
            elif name == "write_boot" and not args:
                before = len(files)
                add("kernel", optional=True)
                for target in ("dtb", "dlkm", "dtbo") + DLKM:
                    add(target, optional=True)
                need(len(files) > before, where + "write_boot found no files to flash")
            elif name in ("flash_kernel", "flash_dtb", "flash_dlkm", "flash_dtbo") and len(args) < 2:
                add(name[6:], *args)
            elif name == "flash_generic" and 1 <= len(args) <= 2 and args[0] in PARTITIONS:
                add(args[0], *args[1:])
            elif name == "remove_dlkm" and len(args) == 1 and args[0] in DLKM:
                removed.append(args[0])
            else:
                raise ValueError(where + "not supported: " + " ".join(cmd))
    for n in removed:
        need(n not in files, "anykernel.sh: both flash and remove " + n)
    need(files or removed, "anykernel.sh flashes nothing")
    return files, sorted(set(removed)), [m for m in messages if m]

def plan(z):
    """The same three values from either script in an open zip."""
    names = set(z.namelist())
    scripts = [n for n in ("anykernel.sh", "flash.sh") if n in names]
    need(len(scripts) == 1, "the zip needs anykernel.sh or flash.sh at its root (one of them)")
    text = z.read(scripts[0]).decode("utf-8", "replace")
    if scripts[0] == "anykernel.sh":
        return anykernel(text, names)
    cfg = config(text)
    wanted = [("kernel", "kernel_image", "flash_kernel"), ("dtbo", "dtbo_image", "flash_dtbo"),
              ("dlkm", "dlkm_ramdisk", "flash_dlkm_ramdisk")] + [(n, n + "_image", "flash_" + n) for n in DLKM]
    files = {}
    for target, key, switch in wanted:
        if cfg[switch]:
            need(cfg[key] in names, "the zip has no file " + cfg[key])
            files[target] = cfg[key]
    return files, [n for n in DLKM if cfg["remove_" + n]], []

def raw_kernel(data):
    """A raw ARM64 Image from Image, Image.gz or Image.lz4, checked like the loader checks it."""
    if data[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(31)
        try:
            data = d.decompress(data) + d.flush()
        except zlib.error:
            raise ValueError("damaged gzip kernel") from None
        need(d.eof and not d.unused_data, "gzip kernel is cut short or has data appended")
    elif data[:4] == LZ4:
        data = lz4_unpack(data)
    need(len(data) >= 64 and data[56:60] == b"ARM\x64", "kernel is not an ARM64 Image")
    offset, size = struct.unpack_from("<QQ", data, 8)
    need(offset == 0 and 0x10000 <= size <= 0x10000000 and len(data) <= 0x8000000,
         "the loader does not handle this kernel header or size")
    return bytes(data)

def boot_parts(img):
    need(len(img) >= PAGE and img[:8] == b"ANDROID!" and struct.unpack_from("<I", img, 40)[0] == 4,
         "not a v4 boot image")
    ksize, rsize = struct.unpack_from("<II", img, 8)
    start = PAGE + pad(ksize)
    ramdisk = img[start:start + rsize]
    need(len(ramdisk) == rsize, "boot.img is truncated")
    return ramdisk

def replace_kernel(img, kernel):
    ramdisk = boot_parts(img)
    header = bytearray(img[:PAGE])
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 1580, 0)      # old signature no longer matches
    out = bytes(header) + padded(kernel) + padded(ramdisk)
    return out + bytes(max(0, len(img) - len(out)))

def has_patched_init(img):
    return b"sky: device setup failed" in lz4_unpack(boot_parts(img))

def cpio_init(cpio):
    """The data of /init in a cpio archive."""
    pos = 0
    while pos < len(cpio):
        if cpio[pos] == 0:
            pos += 1
            continue
        head = cpio[pos:pos + 110]
        need(len(head) == 110 and head[:6] == b"070701", "damaged cpio")
        size, namelen = int(head[54:62], 16), int(head[94:102], 16)
        data = pos + pad(110 + namelen, 4)
        need(data + size <= len(cpio), "truncated cpio")
        if cpio[pos + 110:pos + 110 + namelen - 1] in (b"init", b"./init", b"/init"):
            return cpio[data:data + size]
        pos = data + pad(size, 4)
    raise ValueError("the ramdisk has no /init")

def new_boot(img, old):
    """A whole boot.img for the test ROM. It gets the property, and the old test boot's init if it has none."""
    ramdisk = boot_parts(img)
    kernel = raw_kernel(img[PAGE:PAGE + struct.unpack_from("<I", img, 8)[0]])
    out = replace_kernel(img, kernel)
    if b"sky: device setup failed" not in lz4_unpack(ramdisk):
        need(has_patched_init(old), "neither boot.img has the patched init")
        init = cpio_init(lz4_unpack(boot_parts(old)))
        out = patch_ramdisk.patch(out + bytes(pad(len(init))), init)
        print("NOTE: kept the patched init. It must match the new boot.img's Android version.")
    elif not patch_ramdisk.has_prop(lz4_unpack(ramdisk)):
        new = patch_ramdisk.patch(out + bytes(32 << 20), cpio_init(lz4_unpack(ramdisk)))
        ksize, rsize = struct.unpack_from("<II", new, 8)
        out = new[:PAGE + pad(ksize) + pad(rsize)]
    return out

def trees(dtb):
    """The number of device trees in a vendor_boot dtb section."""
    pos = count = 0
    while pos < len(dtb):
        need(dtb[pos:pos + 4] == b"\xd0\x0d\xfe\xed" and pos + 8 <= len(dtb), "not a dtb")
        size = struct.unpack_from(">I", dtb, pos + 4)[0]
        need(40 <= size <= len(dtb) - pos, "dtb is cut short")
        pos += size
        count += 1
    need(count, "dtb is empty")
    return count

def whole_vendor_boot(img):
    """A whole vendor_boot for the test ROM, checked and with the panic target key removed."""
    _, frags, dtb, _ = vendor_read(img)
    need(sum(struct.unpack_from("<I", f[0], 8)[0] == 3 for f in frags) == 1,
         "vendor_boot needs exactly one dlkm ramdisk (sky needs it)")
    trees(dtb)
    need(struct.unpack_from("<I", img, 24)[0] <= 0x8000000, "vendor ramdisk is too large for the loader")
    return strip_bootconfig.strip(img)

def vendor_read(img):
    """(header, [[table entry, fragment]], dtb, bootconfig) of a v4 vendor_boot."""
    need(len(img) >= PAGE and img[:8] == b"VNDRBOOT" and struct.unpack_from("<I", img, 8)[0] == 4
         and struct.unpack_from("<I", img, 12)[0] == PAGE, "not a v4 vendor_boot with 4096 pages")
    vsize = struct.unpack_from("<I", img, 24)[0]
    hsize, dsize = struct.unpack_from("<II", img, 2096)
    tsize, count, esize, bsize = struct.unpack_from("<IIII", img, 2112)
    at = pad(hsize)
    dtb_at = at + pad(vsize)
    table_at = dtb_at + pad(dsize)
    bc_at = table_at + pad(tsize)
    need(count and esize >= 108 and tsize == count * esize and bc_at + bsize <= len(img),
         "vendor_boot is truncated or has a bad ramdisk table")
    frags = []
    for i in range(count):
        entry = bytearray(img[table_at + i * esize:table_at + (i + 1) * esize])
        size, offset = struct.unpack_from("<II", entry)
        need(offset + size <= vsize, "vendor_boot ramdisk table points outside")
        frags.append([entry, img[at + offset:at + offset + size]])
    return img[:at], frags, img[dtb_at:dtb_at + dsize], img[bc_at:bc_at + bsize]

def vendor_write(header, frags, dtb, bootconfig, length=0):
    header = bytearray(header)
    ramdisk, table = bytearray(), bytearray()
    for entry, data in frags:
        struct.pack_into("<II", entry, 0, len(data), len(ramdisk))
        ramdisk += data
        table += entry
    struct.pack_into("<I", header, 24, len(ramdisk))
    out = bytes(header) + padded(bytes(ramdisk)) + padded(dtb) + padded(bytes(table)) + padded(bootconfig)
    return out + bytes(max(0, length - len(out)))

def drop_mounts(text, names):
    """fstab text without the lines that mount /NAME."""
    gone = {"/" + n for n in names}
    return "".join(l for l in text.splitlines(True)
                   if l.lstrip().startswith("#") or len(l.split()) < 2 or l.split()[1] not in gone)

def cpio_drop_mounts(cpio, names):
    """The same for every fstab file inside a cpio archive."""
    out, pos = bytearray(), 0
    while pos < len(cpio):
        if cpio[pos] == 0:
            out.append(0)
            pos += 1
            continue
        head = cpio[pos:pos + 110]
        need(len(head) == 110 and head[:6] == b"070701", "damaged cpio")
        f = [int(head[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
        data = pos + pad(110 + f[11], 4)
        end = data + pad(f[6], 4)
        need(data + f[6] <= len(cpio), "truncated cpio")
        name = cpio[pos + 110:pos + 110 + f[11] - 1]
        if name.split(b"/")[-1].startswith(b"fstab") and f[1] & 0o170000 == 0o100000:
            new = drop_mounts(cpio[data:data + f[6]].decode("latin-1"), names).encode("latin-1")
            f[6] = len(new)
            out += b"070701" + b"".join(b"%08X" % v for v in f) + cpio[pos + 110:data]
            out += new + bytes(pad(len(new), 4) - len(new))
        else:
            out += cpio[pos:end]
        pos = end
    return bytes(out)

def new_vendor_boot(img, dlkm, removed, new_dtb=None):
    """Swap the dlkm fragment and/or the dtb, take removed partitions out of the ramdisk fstabs."""
    header, frags, dtb, bootconfig = vendor_read(img)
    if removed:
        for frag in frags:
            old = lz4_unpack(frag[1])
            new = cpio_drop_mounts(old, removed)
            if new != old:
                frag[1] = lz4_pack(new)
    if dlkm is not None:
        hits = [f for f in frags if struct.unpack_from("<I", f[0], 8)[0] == 3]     # type DLKM
        need(len(hits) == 1, "vendor_boot needs exactly one dlkm ramdisk, found %d" % len(hits))
        if dlkm[:6] == b"070701":
            dlkm = lz4_pack(dlkm)
        need(lz4_unpack(dlkm)[:6] == b"070701", "the dlkm ramdisk is not a cpio archive")
        hits[0][1] = dlkm
    if new_dtb is not None:
        count = trees(new_dtb)
        try:
            if count != trees(dtb):
                print("WARNING: the new dtb has %d trees, the old one %d." % (count, trees(dtb)))
        except ValueError:
            print("WARNING: the old dtb could not be read; replacing it.")
        dtb = new_dtb
        header = bytearray(header)
        struct.pack_into("<I", header, 2100, len(dtb))
    out = vendor_write(header, frags, dtb, bootconfig, len(img))
    need(struct.unpack_from("<I", out, 24)[0] <= 0x8000000, "vendor ramdisk is too large for the loader")
    return out

def fs_type(head):
    if head[1024:1028] == b"\xe2\xe1\xf5\xe0":
        return "erofs"
    if head[1080:1082] == b"\x53\xef":
        return "ext4"
    return None

def new_cfg(text, values):
    """Refresh the sum_ lines of entry rom. Lines that are not there are not added."""
    out, rom = [], False
    for line in text.splitlines(True):
        f = line.split()
        if f[:1] == ["entry"]:
            rom = f[1:] == ["rom"]
        elif rom and f and f[0] in values:
            line = "  %-12s %08X\n" % (f[0], values[f[0]])
        out.append(line)
    return "".join(out)

# ---- phone only below ----

def rebuild_tree(new, cfg, work, merge_dt):
    """rom.dtb, main.drop and boot.cfg for the new images, matched to this board like Flash ROM does."""
    hand = rom_dtb.by_hand_in(cfg)
    bc = rom_dtb.read(rom_dtb.BOOTCONFIG).decode("latin-1").replace("\0", "")
    main_vb = read(rom_dtb.slot_partition("vendor_boot"))
    ref = [None, None] if hand else [main_vb, read(rom_dtb.slot_partition("dtbo"))]
    drop = rom_dtb.main_drop(read(rom_dtb.slot_partition("boot")), main_vb, bc)
    n, m, base, over = rom_dtb.pick(new["vendor_boot.img"], new["dtbo.img"], *ref, bc, hand)
    data = rom_dtb.build(base, over, merge_dt, os.path.join(work, "rom.dtb"), rom_dtb.FDT)
    print("device tree: the ROM's DTB %d and overlay %d" % (n, m))
    new["vendor_boot.img"], new["dtbo.img"] = rom_dtb.trimmed(new["vendor_boot.img"], new["dtbo.img"], n, m)
    return data, drop, rom_dtb.set_tree(cfg, rom_dtb.tree_lines(data, drop, hand))

def sh(*cmd):
    print("+", *cmd, flush=True)
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()

def read(path):
    with open(path, "rb") as f:
        return f.read()

def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())

def vendor_fstabs(vendor_img, mnt, names):
    """Edit the fstab inside the test vendor (ext4, made by vendor_ext4.sh). Same inode, so labels stay."""
    os.makedirs(mnt, exist_ok=True)
    sh("mount", "-t", "ext4", "-o", "rw,loop", vendor_img, mnt)
    try:
        etc = os.path.join(mnt, "etc")
        for name in sorted(os.listdir(etc)):
            path = os.path.join(etc, name)
            if not name.startswith("fstab") or os.path.islink(path):
                continue
            with open(path, encoding="latin-1", newline="") as f:
                text = f.read()
            with open(path, "w", encoding="latin-1", newline="") as f:
                f.write(drop_mounts(text, names))
    finally:
        sh("umount", mnt)

def build_super(files, removed, work, imgtool, lpunpack, lpmake):
    """Unpack the test super, change the dlkm partitions, pack a new one. Changes nothing yet."""
    parts = os.path.join(work, "parts")
    os.makedirs(parts)
    sh(imgtool, "unmap")
    dev = sh(imgtool, "map", "super").splitlines()[-1]
    try:
        size = int(sh("blockdev", "--getsize64", dev))
        free = shutil.disk_usage(work).free
        need(free > 2 * size + (8 << 30), "/data needs %d MiB free, has %d MiB"
             % ((2 * size + (8 << 30)) >> 20, free >> 20))
        sh(lpunpack, dev, parts)
    finally:
        sh(imgtool, "unmap-image", "super")
    for name in sorted(os.listdir(parts)):
        path = os.path.join(parts, name)
        if name.endswith("_b.img") and not os.path.getsize(path):
            os.remove(path)
            continue
        base = name[:-len("_a.img")]
        need(name.endswith("_a.img") and base in make_super.NAMES, "unexpected partition in test super: " + name)
        os.rename(path, os.path.join(parts, base + ".img"))
    for n in DLKM:
        path = os.path.join(parts, n + ".img")
        if n in removed and os.path.exists(path):
            os.remove(path)
        if n in files:
            new = files[n]
            kind = fs_type(new[:2048])
            need(kind, n + " image must be a raw (not sparse) erofs or ext4 image")
            if os.path.exists(path):
                with open(path, "rb") as f:
                    old = fs_type(f.read(2048))
                need(kind == old, "%s is %s but the ROM uses %s: the fstab would not mount it" % (n, kind, old))
            else:
                print("WARNING: the ROM had no %s. Its fstab must already list it, or it is not mounted." % n)
            write(path, new)
    if removed:
        vendor_fstabs(os.path.join(parts, "vendor.img"), os.path.join(work, "mnt"), removed)
    output = os.path.join(work, "super.img")
    cmd = make_super.command(parts, output)
    cmd[0] = lpmake
    sh(*cmd)
    shutil.rmtree(parts)
    return output

def flash(zip_path, work, imgtool, lpunpack, lpmake, yes):
    need(sh("getprop", "ro.product.device") == "sky", "this phone is not sky")
    need(not sh("getprop", "ro.boot.sky_loader"), "you are in the test boot; reboot to the main ROM (Volume Up)")
    with zipfile.ZipFile(zip_path) as z:
        chosen, removed, messages = plan(z)
        files = {target: z.read(name) for target, name in chosen.items()}
        if "anykernel.sh" in z.namelist():
            print("AnyKernel3 style zip. AnyKernel3 is by osm0sis @ xda-developers.")
    for m in messages:
        print(m)
    for target, name in chosen.items():
        print("flash %s from %s" % (target, name))
    for n in removed:
        print("remove", n)

    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    os.makedirs(CUST, exist_ok=True)
    sh("mount", "-t", "ext4", "/dev/block/by-name/cust", CUST)
    try:
        rom = os.path.join(CUST, "roms", "test1")
        cfg_path = os.path.join(CUST, "multiboot", "boot.cfg")
        old = {n: read(os.path.join(rom, n)) for n in IMAGES}
        old_cfg = read(cfg_path).decode()
        new = dict(old)
        # whole images first, then the parts on top of them
        if "boot" in files:
            new["boot.img"] = new_boot(files["boot"], old["boot.img"])
        if "kernel" in files:
            new["boot.img"] = replace_kernel(new["boot.img"], raw_kernel(files["kernel"]))
        need(has_patched_init(new["boot.img"]), "the test boot.img does not have the patched init")
        need(patch_ramdisk.has_prop(lz4_unpack(boot_parts(new["boot.img"]))),
             "the test boot.img does not set ro.gsid.image_running=1: run Change init first")
        if "vendor_boot" in files:
            new["vendor_boot.img"] = whole_vendor_boot(files["vendor_boot"])
        if removed or "dlkm" in files or "dtb" in files:
            new["vendor_boot.img"] = new_vendor_boot(new["vendor_boot.img"], files.get("dlkm"), removed,
                                                     files.get("dtb"))
        if "dtbo" in files:
            need(files["dtbo"][:4] == b"\xd7\xb7\xab\x1e", "not a dtbo image")
            new["dtbo.img"] = files["dtbo"]
        if ("boot" in files or "kernel" in files) and not {"dlkm", "vendor_boot"} & set(files):
            print("NOTE: the dlkm ramdisk is unchanged. Its modules must match the new kernel.")
        if new["boot.img"] != old["boot.img"]:
            new["boot.img"] = trim_boot(new["boot.img"])
        values = {n: sums.sum32(d) for n, d in sums.parts(new["boot.img"], new["vendor_boot.img"])}
        text = new_cfg(old_cfg, values)
        changed = [n for n in IMAGES if new[n] != old[n]]
        rom_tree = drop = None
        if changed:
            merge_dt = os.environ.get("SKY_MERGE_DT")
            if merge_dt:    # before anything is written
                rom_tree, drop, text = rebuild_tree(new, text, work, merge_dt)
        st = os.statvfs(CUST)
        need(st.f_bavail * st.f_frsize > sum(len(new[n]) for n in changed) + (1 << 20), "cust is too full")

        image = None
        if removed or set(DLKM) & set(files):
            image = build_super(files, removed, work, imgtool, lpunpack, lpmake)

        if not yes and input("Type FLASH to write the test ROM: ") != "FLASH":
            raise ValueError("cancelled, nothing written")
        os.makedirs(BACKUP, exist_ok=True)
        for n in IMAGES:
            write(os.path.join(BACKUP, n), old[n])
        write(os.path.join(BACKUP, "boot.cfg"), old_cfg.encode())
        print("old cust files saved in", BACKUP)
        # super first: if it fails, cust is untouched and the test ROM has no super to boot
        if image:
            sh(imgtool, "delete", "super")
            try:
                sh(imgtool, "write", "super", image)
                sh(imgtool, "verify", "super", image)
            except subprocess.CalledProcessError:
                sh(imgtool, "delete", "super")      # never leave a bad super to boot from
                raise
        if rom_tree:
            for name, data in (("rom.dtb", rom_tree), ("main.drop", drop)):
                if os.path.exists(os.path.join(rom, name)):
                    write(os.path.join(BACKUP, name), read(os.path.join(rom, name)))
                new[name] = data
                changed.append(name)
        for n in changed:
            path = os.path.join(rom, n)
            write(path + ".new", new[n])
            need(read(path + ".new") == new[n], "cust copy of %s differs" % n)
            os.replace(path + ".new", path)
        # last: with old sums left in place a half-written set boots the main ROM
        if text != old_cfg:
            write(cfg_path + ".new", text.encode())
            os.replace(cfg_path + ".new", cfg_path)
        if rom_tree:
            print("rom.dtb and main.drop rebuilt from the new images.")
        elif {"dtb", "dtbo", "vendor_boot"} & set(files):
            print("WARNING: the device tree was not rebuilt (no merge tool). Run tools/sky_flash.sh.")
    finally:
        os.sync()
        sh("umount", CUST)
        shutil.rmtree(work, ignore_errors=True)
    print("Kernel zip flashed to the test ROM.")

def main(argv):
    yes = "--yes" in argv
    args = [a for a in argv[1:] if a != "--yes"]
    if len(args) == 1:
        args += ["/data/local/tmp/sky_kernel", "imgtool", "lpunpack", "lpmake"]
    if len(args) != 5:
        sys.exit(__doc__)
    try:
        flash(*args, yes)
    except (OSError, ValueError, IndexError, EOFError, struct.error, zipfile.BadZipFile,
            zlib.error, KeyError, RuntimeError, subprocess.CalledProcessError) as e:
        sys.exit("STOP: %s" % e)

if __name__ == "__main__":
    main(sys.argv)
