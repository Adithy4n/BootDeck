#!/usr/bin/env python3
"""Keep only one DTB in vendor_boot and one overlay in dtbo.

    python trim_dt.py vendor_boot.img dtbo.img --dtb N --dtbo M [-o folder]
                      [--ref vendor_boot.img dtbo.img]

N and M are androidboot.dtb_idx and dtbo_idx from your phone's /proc/bootconfig.
Without --ref they count entries in the two images given. To trim ANOTHER ROM's
images, pass your main ROM's two images as --ref: N and M then count entries in
those, and the entry with the same msm-id, board-id and model is taken.

Writes vendor_boot_trim.img and dtbo_trim.img. The inputs are not changed. The two
device trees are copied byte for byte, so msm-id, board-id and all else stay.
Any AVB footer is dropped. Needs loader B16 or later."""
import argparse, os, struct, sys

PAGE = 4096
MAGIC = 0xd00dfeed

def be(d, o): return struct.unpack_from(">I", d, o)[0]
def le(d, o): return struct.unpack_from("<I", d, o)[0]
def pad(n): return (n + PAGE - 1) // PAGE * PAGE

def need(ok, why):
    if not ok:
        raise ValueError(why)

def tree(d, what):
    need(len(d) >= 40 and be(d, 0) == MAGIC and be(d, 4) == len(d), what + ": not a whole device tree")
    return d

def root_key(d):
    """msm-id, board-id and model of a tree's root node."""
    p, strings, depth, got = be(d, 8), be(d, 12), 0, {}
    while True:
        tag = be(d, p)
        p += 4
        if tag == 1:
            depth += 1
            p = (d.index(b"\0", p) + 4) & ~3
        elif tag == 2:
            depth -= 1
        elif tag == 3:
            n, s = be(d, p), strings + be(d, p + 4)
            name = bytes(d[s:d.index(b"\0", s)])
            if depth == 1 and name in (b"qcom,msm-id", b"qcom,board-id", b"model"):
                got[name] = bytes(d[p + 8:p + 8 + n])
            p = (p + 8 + n + 3) & ~3
        elif tag != 4:
            break
    need(b"qcom,msm-id" in got and b"qcom,board-id" in got, "tree has no msm-id or board-id")
    return got[b"qcom,msm-id"], got[b"qcom,board-id"], got.get(b"model")

def chosen_bootargs(d):
    """/chosen bootargs of a tree, or b""."""
    p, strings, stack = be(d, 8), be(d, 12), []
    while True:
        tag = be(d, p)
        p += 4
        if tag == 1:
            e = d.index(b"\0", p)
            stack.append(bytes(d[p:e]))
            p = (e + 4) & ~3
        elif tag == 2:
            stack.pop()
        elif tag == 3:
            n, s = be(d, p), strings + be(d, p + 4)
            if stack == [b"", b"chosen"] and bytes(d[s:d.index(b"\0", s)]) == b"bootargs":
                return bytes(d[p + 8:p + 8 + n])
            p = (p + 8 + n + 3) & ~3
        elif tag != 4:
            return b""

def match(trees, ref, what):
    """The index in trees of the entry that is for the same board as ref."""
    key = root_key(ref)
    hits = []
    for i, d in enumerate(trees):
        try:
            if root_key(d) == key:
                hits.append(i)
        except (ValueError, struct.error):
            pass
    need(hits and len({trees[i] for i in hits}) == 1,
         "%s: %d different entries match the reference" % (what, len(hits)))
    return hits[0]

def dtb_list(v):
    """The layout of a vendor_boot and its DTBs."""

    need(len(v) >= PAGE and v[:8] == b"VNDRBOOT" and le(v, 8) == 4, "not a v4 vendor_boot")
    need(le(v, 12) == PAGE, "page size is not 4096")
    hsize, rsize, dsize = le(v, 2096), le(v, 24), le(v, 2100)
    tsize, bsize = le(v, 2112), le(v, 2124)
    at = pad(hsize) + pad(rsize)
    rest = at + pad(dsize)
    end = rest + pad(tsize) + bsize if tsize or bsize else at + dsize
    need(end <= len(v), "vendor_boot is truncated")
    dtbs, p = [], at
    while p < at + dsize:
        need(p + 8 <= at + dsize and be(v, p) == MAGIC, "bad DTB list")
        n = be(v, p + 4)
        need(40 <= n <= at + dsize - p, "bad DTB size")
        dtbs.append(v[p:p + n])
        p += n
    return (hsize, tsize, bsize, at, rest), dtbs

def trim_vendor_boot(v, want):
    (hsize, tsize, bsize, at, rest), dtbs = dtb_list(v)
    need(0 <= want < len(dtbs), "there is no DTB %d (found %d)" % (want, len(dtbs)))
    d = tree(dtbs[want], "DTB %d" % want)
    head = bytearray(v[:pad(hsize)])
    struct.pack_into("<I", head, 2100, len(d))
    out = bytes(head) + v[pad(hsize):at] + d.ljust(pad(len(d)), b"\0")
    for size in (tsize, bsize):     # ramdisk table (dlkm) and bootconfig, as they were
        out += v[rest:rest + size].ljust(pad(size), b"\0")
        rest += pad(size)
    return out

def overlay_list(t):
    """(table entry offset, tree) for every overlay."""
    need(len(t) >= 32 and be(t, 0) == 0xd7b7ab1e, "not a dtbo image")
    hsize, esize, count, table = be(t, 8), be(t, 12), be(t, 16), be(t, 20)
    need(hsize == 32 and esize == 32, "unknown dtbo table layout")
    need(0 < count <= 1024 and table + count * esize <= len(t), "bad dtbo table")
    found = []
    for i in range(count):
        e = table + i * esize
        size, off = be(t, e), be(t, e + 4)
        need(off + size <= len(t), "dtbo is truncated")
        found.append((e, t[off:off + size]))
    return found

def trim_dtbo(t, want):
    found = overlay_list(t)
    need(0 <= want < len(found), "there is no overlay %d (found %d)" % (want, len(found)))
    e, d = found[want]
    d = tree(d, "overlay %d (compressed overlays are not handled)" % want)
    head = bytearray(t[:32])
    struct.pack_into(">I", head, 4, 64 + len(d))
    struct.pack_into(">II", head, 16, 1, 32)
    entry = bytearray(t[e:e + 32])      # id, rev and custom fields stay
    struct.pack_into(">I", entry, 4, 64)
    out = bytes(head + entry) + d
    return out.ljust(pad(len(out)), b"\0")

def trim_boot(b):
    """boot.img without the empty space after the ramdisk (and without the unused signature)."""
    need(len(b) >= PAGE and b[:8] == b"ANDROID!" and le(b, 40) == 4, "not a v4 boot image")
    k, r = le(b, 8), le(b, 12)
    end = PAGE + pad(k) + pad(r)
    need(PAGE + pad(k) + r <= len(b), "boot.img is truncated")
    head = bytearray(b[:PAGE])
    struct.pack_into("<I", head, 1580, 0)
    return bytes(head) + b[PAGE:end].ljust(end - PAGE, b"\0")

def main(argv):
    if argv[1:2] == ["--boot"] and len(argv) == 3:     # in place, a staged copy for cust only
        try:
            with open(argv[2], "rb") as f:
                out = trim_boot(f.read())
        except (ValueError, OSError, struct.error) as e:
            sys.exit("STOP: %s" % e)
        with open(argv[2], "wb") as f:
            f.write(out)
        print("boot.img: trimmed to %d bytes" % len(out))
        return
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("vendor_boot")
    ap.add_argument("dtbo")
    ap.add_argument("--dtb", type=int, required=True)
    ap.add_argument("--dtbo", type=int, required=True, dest="dtbo_idx")
    ap.add_argument("--ref", nargs=2, metavar=("VENDOR_BOOT", "DTBO"))
    ap.add_argument("-o", default=".", dest="folder")
    a = ap.parse_args(argv[1:])
    read = lambda f: open(f, "rb").read()
    try:    # both are checked before either file is written
        v, t, n, m = read(a.vendor_boot), read(a.dtbo), a.dtb, a.dtbo_idx
        if a.ref:
            refs = dtb_list(read(a.ref[0]))[1], [d for _, d in overlay_list(read(a.ref[1]))]
            need(0 <= n < len(refs[0]) and 0 <= m < len(refs[1]), "no such entry in the reference")
            n = match(dtb_list(v)[1], refs[0][n], "DTB")
            m = match([d for _, d in overlay_list(t)], refs[1][m], "overlay")
        outs = {"vendor_boot_trim.img": trim_vendor_boot(v, n),
                "dtbo_trim.img": trim_dtbo(t, m)}
    except (ValueError, OSError, struct.error) as e:
        sys.exit("STOP: %s" % e)
    print("taking DTB %d and overlay %d" % (n, m))
    for name, data in outs.items():
        with open(os.path.join(a.folder, name), "wb") as f:
            f.write(data)
        print(name, len(data))

if __name__ == "__main__":
    main(sys.argv)
