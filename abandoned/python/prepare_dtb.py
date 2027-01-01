#!/usr/bin/env python3
"""Make the device tree for a boot.cfg "dtb" line from a ROM's own images.

    python prepare_dtb.py vendor_boot.img dtbo.img --list
    python prepare_dtb.py vendor_boot.img dtbo.img --dtb N --dtbo M -o rom.dtb

--list shows every DTB and overlay with its IDs. Pick the pair for your phone
(SM4450 has msm-id 0x238 or 0x25a). The indexes belong to THESE images; another
ROM's order differs from the dtb_idx/dtbo_idx in your /proc/bootconfig.
Needs a C compiler (Termux: pkg install clang). Runs from the repo."""
import argparse, os, struct, subprocess, sys, tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
sys.path.insert(0, HERE)
from trim_dt import dtb_list, overlay_list, root_key, need, tree

LIB = os.path.join(REPO, "references", "pipa_bootloader", "libfdt")

def words(v):
    return " ".join("0x%x" % x for x in struct.unpack(">%dI" % (len(v) // 4), v))

def show(kind, trees):
    for i, d in enumerate(trees):
        try:
            msm, board, model = root_key(d)
            print("%s %2d  msm-id %s  board-id %s  %s" % (kind, i, words(msm), words(board),
                  (model or b"").rstrip(b"\0").decode(errors="replace")))
        except (ValueError, struct.error):
            print("%s %2d  no IDs" % (kind, i))

def total(d):
    """The loader's sum (sum_mem in stub.c)."""
    h = 0
    for (w,) in struct.iter_unpack("<I", d + bytes(-len(d) % 4)):
        h = (h * 31 + w) & 0xffffffff
    return h

def build(folder):
    exe = os.path.join(folder, "merge_dt")
    src = [os.path.join(REPO, "tools", "merge_dt.c")]
    src += [os.path.join(REPO, "loader", n) for n in ("prepare.c", "merge.c")]
    src += [os.path.join(LIB, n + ".c") for n in
            ("fdt", "fdt_ro", "fdt_rw", "fdt_wip", "fdt_sw", "fdt_overlay", "fdt_strerror")]
    cc = os.environ.get("CC", "cc")
    subprocess.run([cc, "-O2", "-w", "-I" + LIB, "-I" + os.path.join(REPO, "loader"),
                    *src, "-o", exe], check=True)
    return exe

def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("vendor_boot")
    ap.add_argument("dtbo")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dtb", type=int)
    ap.add_argument("--dtbo", type=int, dest="dtbo_idx")
    ap.add_argument("-o", dest="out", default="rom.dtb")
    a = ap.parse_args(argv[1:])
    try:
        dtbs = dtb_list(open(a.vendor_boot, "rb").read())[1]
        overs = [d for _, d in overlay_list(open(a.dtbo, "rb").read())]
        if a.list:
            show("DTB    ", dtbs)
            show("overlay", overs)
            return
        need(a.dtb is not None and a.dtbo_idx is not None, "give --dtb and --dtbo (see --list)")
        need(0 <= a.dtb < len(dtbs) and 0 <= a.dtbo_idx < len(overs), "no such entry")
        with tempfile.TemporaryDirectory() as t:
            names = []
            for n, d in (("base.dtb", dtbs[a.dtb]), ("over.dtbo", overs[a.dtbo_idx])):
                names.append(os.path.join(t, n))
                with open(names[-1], "wb") as f:
                    f.write(tree(d, n))
            subprocess.run([build(t), *names, a.out], check=True)
    except (ValueError, OSError, struct.error, subprocess.CalledProcessError) as e:
        sys.exit("STOP: %s" % e)
    d = open(a.out, "rb").read()
    print(a.out, len(d))
    print("boot.cfg lines for this entry:\n  dtb /roms/test1/%s\n  sum_dtb %08X" %
          (os.path.basename(a.out), total(d)))

if __name__ == "__main__":
    main(sys.argv)
