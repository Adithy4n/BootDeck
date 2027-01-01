#!/usr/bin/env python3
"""Replace /init in the ramdisk of a COPY of a test boot.img (v4, lz4 legacy). No lz4 tool needed.
Also sets persist.sys.disable_rescue=true and ro.gsid.image_running=1 in the ramdisk's build.prop: gatekeeperd then does not call deleteAllUsers()
and offsets its user IDs, and Weaver slots are recorded as a GSI's. Never boot a test ROM without it.
usage: patch_ramdisk.py boot.img NEW_INIT OUTPUT
NEW_INIT is the patched first-stage init (static ARM64 ELF). This tool does not build it."""
import struct, sys

PAGE = 4096
LZ4 = b"\x02\x21\x4c\x18"   # lz4 legacy, what the kernel expects
pad = lambda n, a: (n + a - 1) // a * a

PROP_FILE = b"system/etc/ramdisk/build.prop"     # second-stage init loads it from here
# Rescue Party off too: a crash loop in the test ROM must not lead to a wipe prompt
PROPS = {b"ro.gsid.image_running": b"1", b"persist.sys.disable_rescue": b"true"}

def with_prop(text):
    lines = [l for l in text.splitlines() if l.split(b"=")[0].strip() not in PROPS]
    return b"\n".join(lines + [k + b"=" + v for k, v in PROPS.items()]) + b"\n"

def rewrite(cpio, names, change):
    """Replace the data of every regular file called one of names with change(data). (cpio, count)"""
    out, pos, found = bytearray(), 0, 0
    while pos < len(cpio):
        if cpio[pos] == 0:                       # padding between archives
            out.append(0)
            pos += 1
            continue
        head = cpio[pos:pos + 110]
        if len(head) < 110 or head[:6] != b"070701":
            raise ValueError("damaged cpio")
        f = [int(head[6 + 8 * i:14 + 8 * i], 16) for i in range(13)]
        size, namelen = f[6], f[11]
        data = pos + pad(110 + namelen, 4)
        end = data + pad(size, 4)
        if data + size > len(cpio):
            raise ValueError("truncated cpio")
        name = cpio[pos + 110:pos + 110 + namelen - 1]
        if name in (names, b"./" + names, b"/" + names):
            if f[1] & 0o170000 != 0o100000:
                raise ValueError("/%s is not a regular file" % names.decode())
            new = change(cpio[data:data + size])
            f[6] = len(new)
            entry = b"070701" + b"".join(b"%08X" % v for v in f) + cpio[pos + 110:data]
            out += entry + new + bytes(pad(len(new), 4) - len(new))
            found += 1
        else:
            out += cpio[pos:end]
        pos = end
    return bytes(out), found

def replace_init(cpio, init):
    out, found = rewrite(cpio, b"init", lambda old: init)
    if found != 1:
        raise ValueError(f"expected one /init, found {found}")
    return out

def add_prop(cpio):
    out, found = rewrite(cpio, PROP_FILE, with_prop)
    if not found:
        raise ValueError("the ramdisk has no /%s: cannot protect the main ROM's lock screen" % PROP_FILE.decode())
    return out

def has_prop(cpio):
    """True if the last build.prop in the ramdisk sets the properties."""
    seen = []
    def look(text):
        seen.append(with_prop(text).split() == text.split())
        return text
    rewrite(cpio, PROP_FILE, look)
    return bool(seen) and seen[-1]

BLOCK = 8 << 20          # lz4 legacy: each block unpacks to at most 8 MB

def _unblock(src):
    out, i, n = bytearray(), 0, len(src)
    def length(v):
        nonlocal i
        if v == 15:
            while True:
                c = src[i]
                i += 1
                v += c
                if c != 255:
                    break
        return v
    while i < n:
        token = src[i]
        i += 1
        lit = length(token >> 4)
        if i + lit > n:
            raise ValueError("damaged lz4: literals past the end")
        out += src[i:i + lit]
        i += lit
        if i == n:
            break
        off = src[i] | src[i + 1] << 8
        i += 2
        size = length(token & 15) + 4
        if off == 0 or off > len(out) or len(out) + size > BLOCK:
            raise ValueError("damaged lz4: bad match")
        if off >= size:
            out += out[-off:len(out) - off + size]
        else:                               # overlapping match repeats itself
            out += (out[-off:] * (size // off + 1))[:size]
    if len(out) > BLOCK:
        raise ValueError("damaged lz4: block too large")
    return out

def _block(src):
    """Greedy LZ4 block compressor. Larger output than lz4 -9, same format."""
    out, n, anchor, i, seen = bytearray(), len(src), 0, 0, {}

    def emit(lit, off=0, size=0):
        m = size - 4 if off else 0
        out.append(min(len(lit), 15) << 4 | min(m, 15))
        def extra(v):
            if v >= 15:
                q, r = divmod(v - 15, 255)
                out.extend(b"\xff" * q)
                out.append(r)
        extra(len(lit))
        out.extend(lit)
        if off:
            out.extend(struct.pack("<H", off))
            extra(m)

    # Format rules: no match starts in the last 12 bytes, the last 5 are literals.
    while i < n - 12:
        key = src[i:i + 4]
        j = seen.get(key)
        seen[key] = i
        if j is None or i - j > 65535:
            i += 1 + ((i - anchor) >> 6)    # skip faster through data with no matches
            continue
        size, limit = 4, n - 5 - i
        while size + 32 <= limit and src[i + size:i + size + 32] == src[j + size:j + size + 32]:
            size += 32
        while size < limit and src[i + size] == src[j + size]:
            size += 1
        emit(src[anchor:i], i - j, size)
        i += size
        anchor = i
    emit(src[anchor:])
    return out

def lz4_pack(data):
    out = bytearray(LZ4)
    for a in range(0, len(data), BLOCK):
        c = _block(bytes(data[a:a + BLOCK]))
        out += struct.pack("<I", len(c)) + c
    return bytes(out)

def lz4_unpack(data):
    if data[:4] != LZ4:
        raise ValueError("not lz4 legacy")
    out, i = bytearray(), 4
    while i < len(data):
        if data[i:i + 4] == LZ4:            # another stream appended
            i += 4
            continue
        if i + 4 > len(data):
            raise ValueError("damaged lz4: short block header")
        size = struct.unpack_from("<I", data, i)[0]
        i += 4
        if size == 0 or i + size > len(data):
            raise ValueError("damaged lz4: bad block size")
        try:
            out += _unblock(data[i:i + size])
        except IndexError:
            raise ValueError("damaged lz4: block ends early") from None
        i += size
    return bytes(out)

def patch(img, init):
    if len(img) < PAGE or img[:8] != b"ANDROID!" or struct.unpack_from("<I", img, 40)[0] != 4:
        raise ValueError("not a v4 boot image")
    if len(init) < 20 or init[:4] != b"\x7fELF" or struct.unpack_from("<H", init, 18)[0] != 183:
        raise ValueError("new init is not an ARM64 ELF")
    ksize, rsize = struct.unpack_from("<II", img, 8)
    start = PAGE + pad(ksize, PAGE)
    old = img[start:start + rsize]
    if len(old) != rsize or old[:4] != LZ4:
        raise ValueError("ramdisk is truncated or not lz4 legacy")
    new = lz4_pack(add_prop(replace_init(lz4_unpack(old), init)))
    header = bytearray(img[:PAGE])
    struct.pack_into("<I", header, 12, len(new))
    struct.pack_into("<I", header, 1580, 0)      # old signature no longer matches
    out = bytes(header) + img[PAGE:start] + new + bytes(pad(len(new), PAGE) - len(new))
    if len(out) > len(img):
        raise ValueError("new image is larger than the original")
    return out + bytes(len(img) - len(out))      # same size, old AVB footer dropped

if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    with open(sys.argv[1], "rb") as f, open(sys.argv[2], "rb") as g:
        result = patch(f.read(), g.read())
    with open(sys.argv[3], "xb") as f:           # never overwrites
        f.write(result)
    print("written", sys.argv[3])
