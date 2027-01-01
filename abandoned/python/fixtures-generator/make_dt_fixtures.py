"""Adds dtmatch/ and skyrip/ to tests/fixtures.tar.gz. Golden outputs come from abandoned/python.
usage: python3 make_dt_fixtures.py OUTDIR   (run from the repo root)"""
import io, os, struct, subprocess, sys, zipfile
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.abspath("abandoned/python"))
import trim_dt, collect_dt

out = sys.argv[1]
d, r = os.path.join(out, "dtmatch"), os.path.join(out, "skyrip")
os.makedirs(d + "/want"); os.makedirs(r)

def put(path, data):
    with open(path, "wb") as f:
        f.write(data)

def tree(msm, sub, model, chosen=b"", serial=b""):
    names, body = bytearray(), bytearray()
    def prop(name, val):
        off = len(names)
        names.extend(name + b"\0")
        body.extend(struct.pack(">III", 3, len(val), off) + val + bytes(-len(val) % 4))
    def begin(name):
        n = name + b"\0"
        body.extend(struct.pack(">I", 1) + n + bytes(-len(n) % 4))
    begin(b"")
    prop(b"qcom,msm-id", struct.pack(">2I", msm, 0x10000))
    prop(b"qcom,board-id", struct.pack(">2I", 0, sub))
    prop(b"model", model + b"\0")
    if serial:
        prop(b"serial-number", serial + b"\0")
    if chosen:
        begin(b"chosen")
        prop(b"bootargs", chosen + b"\0")
        body.extend(struct.pack(">I", 2))
    body.extend(struct.pack(">II", 2, 9))
    head = struct.pack(">10I", 0xd00dfeed, 56 + len(body) + len(names), 56, 56 + len(body),
                       40, 17, 16, 0, len(names), len(body))
    return head + bytes(16) + bytes(body) + bytes(names)

def vendor(trees):
    dtbs = b"".join(trees)
    h = bytearray(4096)
    h[:8] = b"VNDRBOOT"
    struct.pack_into("<II", h, 8, 4, 4096)
    struct.pack_into("<I", h, 24, 5000)
    struct.pack_into("<II", h, 2096, 2128, len(dtbs))
    struct.pack_into("<4I", h, 2112, 216, 2, 108, 8)
    return bytes(h) + b"".join(x.ljust(trim_dt.pad(len(x)), b"\0") for x in (b"v" * 5000, dtbs, b"t" * 216, b"a=1\nb=2\n"))

def dtbo(trees):
    t = bytearray(struct.pack(">8I", 0xd7b7ab1e, 0, 32, 32, len(trees), 32, 4096, 0) + bytes(32 * len(trees)))
    for i, x in enumerate(trees):
        struct.pack_into(">8I", t, 32 + 32 * i, len(x), len(t), i, 7, 0, 0, 0, 0)
        t += x
    return bytes(t)

# the reference has the wanted board at 0; the new ROM has it elsewhere
want, qrd, other = tree(568, 0x600, b"Sky 4GB"), tree(568, 0x600, b"QRD"), tree(7, 0, b"Sky 4GB")
over, over2 = tree(568, 0x600, b"Sky 4GB", b"o=1"), tree(568, 0, b"Sky", b"o=2")
put(d + "/ref_vb.img", vendor([want])); put(d + "/ref_dtbo.img", dtbo([over]))
put(d + "/vb.img", vendor([other, qrd, want, want])); put(d + "/dtbo.img", dtbo([over2, over]))
put(d + "/vb_none.img", vendor([other, qrd]))
put(d + "/vb_two.img", vendor([want, tree(568, 0x600, b"Sky 4GB", b"differs")]))
def cli(script, *args, cwd=None):
    subprocess.run([sys.executable, "-B", os.path.abspath("abandoned/python/" + script), *args], check=True,
                   cwd=cwd, stdout=subprocess.DEVNULL)
cli("trim_dt.py", d + "/vb.img", d + "/dtbo.img", "--dtb", "0", "--dtbo", "0",
    "--ref", d + "/ref_vb.img", d + "/ref_dtbo.img", "-o", d + "/want")

# collect-dt: the running tree holds identifiers that must be blanked
abl = tree(568, 0x600, b"Sky", b"androidboot.serialno=1a2b3c4d wifimac=aa:bb:cc:dd:ee:ff x=11:22:33:44:55:66 keep=1",
           b"1a2b3c4d")
put(d + "/abl.dtb", abl)
put(d + "/want/abl.dtb", collect_dt.scrub(abl))
assert b"1a2b3c4d" not in collect_dt.scrub(abl) and b"keep=1" in collect_dt.scrub(abl)

# sky-rip: inputs that must stop it before anything on the phone changes
def vint(v):
    b = bytearray()
    while v > 127:
        b.append(v & 127 | 128); v >>= 7
    return bytes(b + bytes([v]))
def blob(n, b):
    return vint(n << 3 | 2) + vint(len(b)) + b
m = blob(15, blob(1, blob(1, b"g") + blob(3, b"system") + blob(3, b"mi_ext")))
for name, payload in (("unknown.zip", b"CrAU" + struct.pack(">QQI", 2, len(m), 0) + m),
                      ("notpayload.zip", b"PK" + bytes(30))):
    with zipfile.ZipFile(r + "/" + name, "w") as z:
        z.writestr(zipfile.ZipInfo("payload.bin", (2020, 1, 1, 0, 0, 0)), payload)
