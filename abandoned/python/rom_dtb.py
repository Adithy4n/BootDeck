#!/usr/bin/env python3
"""Make the test ROM's own device tree on the phone, from its vendor_boot and dtbo. Writes no partition.

    rom_dtb.py prepare PRE FOLDER MERGE_DT   PRE holds boot.img, vendor_boot.img, dtbo.img from the OTA
    rom_dtb.py cfg BOOT_CFG PRE              add PRE's tree and settings to boot.cfg
    rom_dtb.py conf FILE                     check a rom.conf

The tree, cmdline and bootconfig are the ROM's own. The main ROM's images are read for two things only:
main.drop lists its cmdline words and bootconfig keys so the loader removes them, and the entry is picked by board: the main ROM's DTB and overlay that ABL used (dtb_idx and dtbo_idx in
/proc/bootconfig, read from the active vendor_boot and dtbo) are matched by board-id and msm-id (the lists may differ; the chip must be in them).
FOLDER may hold its own boot.img, vendor_boot.img, dtbo.img (used instead of the OTA's) and rom.conf:
    dtb N / dtbo N       pick by hand (both), counting in the ROM's images
    menu ask|direct      these three change boot.cfg
    timeout N
    default main|rom"""
import argparse, os, re, shutil, struct, subprocess, sys

sys.dont_write_bytecode = True
from sums import sum32
from trim_dt import dtb_list, overlay_list, root_key, need, tree, pad, chosen_bootargs
from trim_dt import trim_vendor_boot, trim_dtbo

IMAGES = ("boot.img", "vendor_boot.img", "dtbo.img")
MAGIC = {"boot.img": b"ANDROID!", "vendor_boot.img": b"VNDRBOOT", "dtbo.img": b"\xd7\xb7\xab\x1e"}
TREE_KEYS = ("dtb", "sum_dtb", "drop", "sum_drop", "kernel")
DT_MAX = 0x200000                   # DT_MAX in loader/stub.c
ON_CUST = "/roms/test1/rom.dtb"
DROP_ON_CUST = "/roms/test1/main.drop"
DROP_MAX = 0x8000                   # DROP_MAX in loader/stub.c
MARK = "# tree picked by hand:"
BOOTCONFIG, FDT = "/proc/bootconfig", "/sys/firmware/fdt"

def read(path):
    with open(path, "rb") as f:
        return f.read()

def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())

# ---- settings ----

def conf(text):
    out = {}
    for line in text.splitlines():
        f = line.split("#")[0].split()
        if not f:
            continue
        need(len(f) == 2, "rom.conf: want 'name value': " + line.strip())
        k, v = f
        need(k not in out, "rom.conf: %s is given twice" % k)
        allowed = {"menu": ("ask", "direct"), "default": ("main", "rom")}
        if k in allowed:
            need(v in allowed[k], "rom.conf: %s must be %s" % (k, " or ".join(allowed[k])))
        elif k in ("dtb", "dtbo", "timeout"):
            need(re.fullmatch("[0-9]{1,3}", v) and (k != "timeout" or int(v) <= 999),
                 "rom.conf: %s must be a number" % k)
            v = int(v)
        else:
            need(False, "rom.conf: unknown setting " + k)
        out[k] = v
    need(("dtb" in out) == ("dtbo" in out), "rom.conf: give both dtb and dtbo, or neither")
    return out

# ---- picking ----

def bootconfig_index(text, name):
    m = re.search(r'^\s*androidboot\.%s\s*=\s*"?([0-9]+)"?' % name, text, re.M)
    return int(m[1]) if m else None

def chips(msm):
    """The (chip id, revision) pairs of a qcom,msm-id."""
    return {msm[i:i + 8] for i in range(0, len(msm) - 7, 8)}

def match(trees, ref, what, chip=None):
    """The index in trees of the entry for the same board as ref.

    board-id (it carries the 4 GB or not variant) must be equal. The same msm-id list is preferred;
    else the entry must name a chip of "chip" (the msm-id of the main ROM's DTB, default ref's)."""
    want = root_key(ref)
    mine = chips(chip or want[0])
    keys = []
    for d in trees:
        try:
            keys.append(root_key(d))
        except (ValueError, struct.error):
            keys.append(None)
    for fits in (lambda k: k == want,                               # with the model name
                 lambda k: k[:2] == want[:2],                       # without it
                 lambda k: k[1] == want[1] and chips(k[0]) & mine):  # msm-id lists differ
        hits = [i for i, k in enumerate(keys) if k and fits(k)]
        if hits:
            need(len({trees[i] for i in hits}) == 1, "%s: entries %s all fit this board; set dtb and dtbo "
                 "in rom.conf" % (what, ", ".join(map(str, hits))))
            return hits[0]
    need(False, "%s: no entry has this board's msm-id and board-id; set dtb and dtbo in rom.conf" % what)

def pick(vendor_boot, dtbo, ref_vendor_boot, ref_dtbo, bootconfig, by_hand=None):
    """(DTB index, overlay index, DTB, overlay) from the ROM's images."""
    dtbs = dtb_list(vendor_boot)[1]
    overs = [d for _, d in overlay_list(dtbo)]
    if by_hand:     # an image trimmed by an earlier flash holds only the picked entry
        n, m = (0 if len(t) == 1 else i for i, t in zip(by_hand, (dtbs, overs)))
        need(n < len(dtbs) and m < len(overs), "rom.conf: the ROM has %d DTBs and %d overlays"
             % (len(dtbs), len(overs)))
    else:
        found, chip = [], None
        for kind, name, trees, refs, what in (
                ("dtb", "dtb_idx", dtbs, dtb_list(ref_vendor_boot)[1], "DTB"),
                ("dtbo", "dtbo_idx", overs, [d for _, d in overlay_list(ref_dtbo)], "overlay")):
            i = 0 if len(refs) == 1 else bootconfig_index(bootconfig, name)
            need(i is not None and i < len(refs), "no usable androidboot.%s in /proc/bootconfig" % name)
            found.append(match(trees, refs[i], what, chip))
            chip = chip or root_key(refs[i])[0]     # the DTB comes first: the chip that is running
        n, m = found
    return n, m, tree(dtbs[n], "DTB %d" % n), tree(overs[m], "overlay %d (compressed is not handled)" % m)

# ---- the tree ----

# ---- what belongs to the main ROM ----

def words(text):
    """Cmdline words; a quoted space does not split."""
    return re.findall(rb'(?:[^ "]|"[^"]*(?:"|$))+', text)

def main_drop(main_boot, main_vendor_boot, bootconfig):
    """The list the loader takes OUT of what ABL passes on: the cmdline words of the main ROM's boot,
    vendor_boot and DTB, and the bootconfig keys of its vendor_boot. Nothing in it reaches the test ROM."""
    need(main_boot[:8] == MAGIC["boot.img"], "cannot read the main ROM's boot")
    (hsize, tsize, bsize, at, rest), dtbs = dtb_list(main_vendor_boot)
    i = 0 if len(dtbs) == 1 else bootconfig_index(bootconfig, "dtb_idx")
    need(i is not None and i < len(dtbs), "no usable androidboot.dtb_idx in /proc/bootconfig")
    args = []
    for text in (main_boot[44:44 + 1536], main_vendor_boot[28:28 + 2048], chosen_bootargs(dtbs[i])):
        args += words(text.split(b"\0")[0].strip())
    start = rest + pad(tsize)
    keys = [l.split(b"=")[0].strip() for l in main_vendor_boot[start:start + bsize].split(b"\0")[0].splitlines()]
    out = [b"a " + w for w in args] + [b"k " + k for k in keys if k and not k.startswith(b"#")]
    data = b"# the main ROM's\n" + b"".join(l + b"\n" for l in dict.fromkeys(out))
    need(len(data) <= DROP_MAX, "the main ROM's list is larger than the loader takes")
    return data

def build(base, overlay, merge_dt, out, fdt):
    """Merge, then refuse what the loader would refuse. Returns the tree written to out."""
    names = [out + ".base", out + ".over"]
    try:
        write(names[0], base)
        write(names[1], overlay)
        hw = [[merge_dt, "--abl-hw", fdt, out]] if os.environ.get("SKY_ABL_HW") == "1" else []
        for cmd in ([merge_dt, *names, out], *hw, [merge_dt, "--cover", fdt, out], [merge_dt, "--check", fdt, out]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            need(r.returncode == 0, r.stderr.strip() or "merge_dt failed")
            print(r.stdout, end="")
    finally:
        for n in names:
            if os.path.exists(n):
                os.remove(n)
    data = read(out)
    need(len(data) <= DT_MAX, "the tree is larger than the loader takes")
    return data

def tree_lines(data, drop, by_hand=None):
    out = ["%s %d %d\n" % (MARK, *by_hand)] if by_hand else []
    out += ["dtb %s\n" % ON_CUST, "sum_dtb %08X\n" % sum32(data),
            "drop %s\n" % DROP_ON_CUST, "sum_drop %08X\n" % sum32(drop)]
    return "".join("  " + l for l in out)

def uses_tree(cfg):
    return any(l.split()[:1] == ["dtb"] for l in cfg.splitlines())

def by_hand_in(cfg):
    m = re.search(r"^\s*%s ([0-9]+) ([0-9]+)\s*$" % re.escape(MARK), cfg, re.M)
    return (int(m[1]), int(m[2])) if m else None

def set_tree(cfg, lines):
    """boot.cfg with entry rom's tree lines replaced by "lines" (may be empty)."""
    out, rom, at = [], False, None
    for line in cfg.splitlines(True):
        f = line.split()
        if f[:1] == ["entry"]:
            rom = f[1:] == ["rom"]
        elif rom and (f[:1] and f[0] in TREE_KEYS or line.strip().startswith(MARK)):
            continue
        out.append(line if line.endswith("\n") else line + "\n")
        if rom and f:
            at = len(out)
    need(at is not None, 'boot.cfg has no "entry rom"')
    out.insert(at, lines)
    return "".join(out)

def set_global(cfg, key, value):
    new, n = re.subn(r"(?m)^%s[ \t]+\S+" % key, lambda m: "%s %s" % (key, value), cfg)
    return new if n else "%s %s\n%s" % (key, value, cfg)

# ---- commands ----

def prepare(pre, folder, merge_dt, ref_boot, ref_vendor_boot, ref_dtbo, bootconfig, fdt):
    from kernel_flash import raw_kernel, replace_kernel, LZ4
    settings_path = os.path.join(folder, "rom.conf")
    settings = conf(read(settings_path).decode()) if os.path.isfile(settings_path) else {}
    for name in IMAGES:
        own = os.path.join(folder, name)
        if os.path.isfile(own):
            need(read(own)[:len(MAGIC[name])] == MAGIC[name], "%s in the folder is not a %s" % (name, name))
            shutil.copyfile(own, os.path.join(pre, name))
            print("%s: using the one in the folder, not the OTA's" % name)
    boot = read(os.path.join(pre, "boot.img"))
    need(boot[:8] == MAGIC["boot.img"], "not a boot image")
    ksize = struct.unpack_from("<I", boot, 8)[0]
    kernel = boot[4096:4096 + ksize]
    if kernel[:2] == b"\x1f\x8b" or kernel[:4] == LZ4:       # the loader needs a raw Image
        boot = replace_kernel(boot, raw_kernel(kernel))
        write(os.path.join(pre, "boot.img"), boot)
        print("kernel: unpacked to a raw Image")
    hand = (settings["dtb"], settings["dtbo"]) if "dtb" in settings else None
    bc = read(bootconfig).decode("latin-1").replace("\0", "")
    main_vb = read(ref_vendor_boot)
    n, m, base, over = pick(read(os.path.join(pre, "vendor_boot.img")), read(os.path.join(pre, "dtbo.img")),
                            None if hand else main_vb, None if hand else read(ref_dtbo), bc, hand)
    drop = main_drop(read(ref_boot), main_vb, bc)
    data = build(base, over, merge_dt, os.path.join(pre, "rom.dtb"), fdt)
    write(os.path.join(pre, "main.drop"), drop)
    trim({name: os.path.join(pre, name) for name in IMAGES[1:]}, n, m)
    lines = tree_lines(data, drop, hand)
    print("device tree: the ROM's DTB %d and overlay %d" % (n, m))
    write(os.path.join(pre, "tree.cfg"), lines.encode())
    keep = "".join("%s %s\n" % (k, settings[k]) for k in ("menu", "timeout", "default") if k in settings)
    write(os.path.join(pre, "global.cfg"), keep.encode())

def trimmed(vendor_boot, dtbo, n, m):
    """The two images with only DTB n and overlay m."""
    return trim_vendor_boot(vendor_boot, n), trim_dtbo(dtbo, m)

def trim(paths, n, m):
    """Trim the copies that go to cust. Never give this the main ROM's partitions."""
    names = IMAGES[1:]
    for name, data in zip(names, trimmed(*(read(paths[x]) for x in names), n, m)):
        write(paths[name], data)
        print("%s: trimmed to %d bytes" % (name, len(data)))

def apply(cfg_path, pre):
    cfg = read(cfg_path).decode()
    cfg = set_tree(cfg, read(os.path.join(pre, "tree.cfg")).decode())
    for line in read(os.path.join(pre, "global.cfg")).decode().splitlines():
        cfg = set_global(cfg, *line.split())
    write(cfg_path, cfg.encode())

def slot_partition(name):
    suffix = subprocess.check_output(["getprop", "ro.boot.slot_suffix"], text=True).strip()
    return "/dev/block/by-name/%s%s" % (name, suffix)     # only ever opened for reading

def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("prepare", "cfg", "conf"))
    ap.add_argument("args", nargs="+")
    ap.add_argument("--ref-boot")
    ap.add_argument("--ref-vendor-boot")
    ap.add_argument("--ref-dtbo")
    ap.add_argument("--bootconfig", default=BOOTCONFIG)
    ap.add_argument("--fdt", default=FDT)
    a = ap.parse_args(argv[1:])
    try:
        if a.command == "conf" and len(a.args) == 1:
            conf(read(a.args[0]).decode())
        elif a.command == "cfg" and len(a.args) == 2:
            apply(*a.args)
        elif a.command == "prepare" and len(a.args) == 3:
            prepare(*a.args, a.ref_boot or slot_partition("boot"),
                    a.ref_vendor_boot or slot_partition("vendor_boot"),
                    a.ref_dtbo or slot_partition("dtbo"), a.bootconfig, a.fdt)
        else:
            sys.exit(__doc__)
    except (ValueError, OSError, IndexError, struct.error, UnicodeDecodeError, subprocess.CalledProcessError) as e:
        sys.exit("STOP: %s" % e)

if __name__ == "__main__":
    main(sys.argv)
