import os, random, struct, sys
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import patch_ramdisk as p

def entry(name, data, mode=0o100750):
    f = [1, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0]
    h = b"070701" + b"".join(b"%08X" % v for v in f) + name + b"\0"
    return h + bytes(p.pad(len(h), 4) - len(h)) + data + bytes(p.pad(len(data), 4) - len(data))

def image(cpio):
    rd = p.lz4_pack(cpio)
    h = bytearray(4096)
    h[:8] = b"ANDROID!"
    struct.pack_into("<III", h, 8, 5000, len(rd), 0)
    struct.pack_into("<I", h, 40, 4)
    return bytes(h) + b"K" * 8192 + rd + bytes(65536)

def fails(*a):
    try:
        p.patch(*a)
    except ValueError:
        return True
    return False

elf = b"\x7fELF" + bytes(14) + struct.pack("<H", 183) + b"new" * 999
end = entry(b"TRAILER!!!", b"", 0)
prop = p.PROP_FILE
good = entry(b"init", b"old") + entry(prop, b"a=1\nro.gsid.image_running=0") + entry(b"other", b"keep") + end
img = image(good)
out = p.patch(img, elf)
size = struct.unpack_from("<I", out, 12)[0]
got = p.lz4_unpack(out[12288:12288 + size])
assert got == entry(b"init", elf) + entry(prop, b"a=1\nro.gsid.image_running=1\npersist.sys.disable_rescue=true\n") + entry(b"other", b"keep") + end
assert p.has_prop(got) and not p.has_prop(good) and not p.has_prop(end)
assert p.add_prop(got) == got
assert fails(image(entry(b"init", b"old") + end), elf)          # no build.prop
assert len(out) == len(img) and out[4096:12288] == img[4096:12288]
assert fails(image(entry(b"other", b"x") + end), elf)          # no init
assert fails(image(entry(b"init", b"/x", 0o120777) + end), elf)  # symlink
assert fails(image(good[:50]), elf)                            # damaged cpio
assert fails(img[:12300], elf)                                 # truncated image
assert fails(img[:12288] + b"XXXX" + img[12292:], elf)         # corrupt ramdisk
assert fails(b"junk", elf) and fails(img, b"not elf")
# lz4 round trips, including a block boundary and incompressible data
rnd = random.Random(1)
noise = bytes(rnd.getrandbits(8) for _ in range(70000))
for d in [bytes(i % 7 for i in range(n)) for n in range(40)] + [noise, noise * 2, bytes(p.BLOCK + 100)]:
    assert p.lz4_unpack(p.lz4_pack(d)) == d
# damaged streams raise ValueError and nothing else
packed = p.lz4_pack(b"abcdefgh" * 500 + noise[:2000])
for _ in range(3000):
    bad = bytearray(packed)
    for _ in range(rnd.randint(1, 4)):
        bad[rnd.randrange(len(bad))] = rnd.getrandbits(8)
    if rnd.random() < 0.3:
        del bad[rnd.randrange(len(bad)):]
    try:
        p.lz4_unpack(bytes(bad))
    except ValueError:
        pass
print("ramdisk: ok")
