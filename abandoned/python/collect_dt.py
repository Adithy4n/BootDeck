#!/usr/bin/env python3
"""Run in Termux, in the folder with abl.dtb, vendor_boot.img and dtbo.img.
    python collect_dt.py [out.zip dtb_idx dtbo_idx]     (indexes default to 8 and 27)
Writes sky-dt.zip: the running device tree with identifiers blanked, DTB 8 and overlay 27."""
import re, struct, sys, zipfile

def be(d, o): return struct.unpack_from(">I", d, o)[0]
def le(d, o): return struct.unpack_from("<I", d, o)[0]

def props(d):
    """Yield (name, value offset, length) for every property of a device tree."""
    assert be(d, 0) == 0xd00dfeed, "not a device tree"
    p, strings = be(d, 8), be(d, 12)
    while True:
        tag = be(d, p); p += 4
        if tag == 1:
            p = (d.index(0, p) + 4) & ~3
        elif tag == 3:
            n, s = be(d, p), strings + be(d, p + 4); p += 8
            yield bytes(d[s:d.index(0, s)]).decode(), p, n
            p = (p + n + 3) & ~3
        elif tag == 9:
            return

SECRET = re.compile(r"serial|mac-address|bd-address|bdaddr|seed|imei|meid|cpuid|unique-?id|(^|,)uid$", re.I)
ARG = re.compile(rb"((?:serialno|cpuid|imei\w*|meid\w*|\w*mac\w*addr\w*|wifimac|btmac)=)([^ \0\n]+)", re.I)
MAC = re.compile(rb"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")

def scrub(tree):
    d = bytearray(tree)
    found = set()
    for name, at, n in props(d):
        value = bytes(d[at:at + n])
        if SECRET.search(name):
            if name == "serial-number":
                found.add(value.rstrip(b"\0"))
            d[at:at + n] = bytes(n)
        for m in ARG.finditer(value):
            found.add(m.group(2))
    out = bytes(d)
    out = ARG.sub(lambda m: m.group(1) + b"X" * len(m.group(2)), out)
    out = MAC.sub(b"XX:XX:XX:XX:XX:XX", out)
    for v in found:     # the same value may sit elsewhere, as text or as a number
        if len(v) >= 6:
            out = out.replace(v, b"X" * len(v))
            if re.fullmatch(rb"[0-9a-fA-F]{8}", v):
                out = out.replace(struct.pack(">I", int(v, 16)), bytes(4))
    assert len(out) == len(tree)
    return out

def base_dtb(v, want=8):
    assert v[:8] == b"VNDRBOOT"
    page = le(v, 12)
    up = lambda n: (n + page - 1) // page * page
    p = up(le(v, 2096)) + up(le(v, 24))
    if be(v, p + 4) == le(v, 2100):     # trimmed: DTB 8 is the only one
        want = 0
    for _ in range(want):
        p += be(v, p + 4)
    assert be(v, p) == 0xd00dfeed
    return v[p:p + be(v, p + 4)]

def overlay(t, want=27):
    if be(t, 16) == 1:                  # trimmed: overlay 27 is the only one
        want = 0
    assert be(t, 0) == 0xd7b7ab1e and be(t, 16) > want
    e = be(t, 20) + want * be(t, 12)
    size, off = be(t, e), be(t, e + 4)
    return t[off:off + size]

if __name__ == "__main__":
    read = lambda f: open(f, "rb").read()
    out = sys.argv[1] if len(sys.argv) > 1 else "sky-dt.zip"
    parts = {"abl.dtb": scrub(read("abl.dtb")),
             "base.dtb": base_dtb(read("vendor_boot.img"), *map(int, sys.argv[2:3])),
             "overlay.dtbo": overlay(read("dtbo.img"), *map(int, sys.argv[3:4]))}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
            print(name, len(data))
    print("written", out)
