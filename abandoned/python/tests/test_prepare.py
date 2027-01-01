#!/usr/bin/env python3
"""tools/prepare_dtb.py on a small vendor_boot and dtbo (builds merge_dt with cc)."""
import os, struct, subprocess, sys, tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, "abandoned/python")
from sums import sum32

def dtb(tree):
    """tree: (name, {prop: bytes}, [children])"""
    names = bytearray()
    def node(name, props, kids):
        n = name.encode() + b"\0"
        out = struct.pack(">I", 1) + n + bytes(-len(n) % 4)
        for k, v in props.items():
            out += struct.pack(">III", 3, len(v), len(names)) + v + bytes(-len(v) % 4)
            names.extend(k.encode() + b"\0")
        return out + b"".join(node(*c) for c in kids) + struct.pack(">I", 2)
    body = node(*tree) + struct.pack(">I", 9)
    total = 56 + len(body) + len(names)
    return struct.pack(">10I", 0xd00dfeed, total, 56, 56 + len(body), 40, 17, 16, 0,
                       len(names), len(body)) + bytes(16) + body + bytes(names)

ids = {"qcom,msm-id": struct.pack(">II", 0x238, 0x10000),
       "qcom,board-id": struct.pack(">II", 0, 0), "model": b"Base\0"}
base = dtb(("", ids, [("soc", {"phandle": struct.pack(">I", 1)}, []),
                      ("__symbols__", {"soc": b"/soc\0"}, [])]))
over = dtb(("", ids, [("fragment@0", {"target": struct.pack(">I", 0xffffffff)},
                       [("__overlay__", {"added": b"yes\0"}, [])]),
                      ("__fixups__", {"soc": b"/fragment@0:target:0\0"}, [])]))
vb = bytearray(4096)
vb[:8] = b"VNDRBOOT"
struct.pack_into("<II", vb, 8, 4, 4096)
struct.pack_into("<II", vb, 2096, 2128, len(base))
vb += base.ljust(4096, b"\0")
dtbo = struct.pack(">8I", 0xd7b7ab1e, 64 + len(over), 32, 32, 1, 32, 4096, 0)
dtbo += struct.pack(">8I", len(over), 64, 0, 0, 0, 0, 0, 0) + over

with tempfile.TemporaryDirectory() as t:
    paths = [os.path.join(t, n) for n in ("vendor_boot.img", "dtbo.img", "rom.dtb")]
    for p, d in zip(paths, (vb, dtbo)):
        open(p, "wb").write(d)
    tool = [os.environ["SKYTOOL"], "prepare-dtb"]
    run = lambda *a: subprocess.run([*tool, paths[0], paths[1], *a],
                                    capture_output=True, text=True)
    r = run("--list")
    assert r.returncode == 0 and "msm-id 0x238 0x10000" in r.stdout and "overlay  0" in r.stdout, r
    r = run("--dtb", "0", "--dtbo", "0", "-o", paths[2])
    assert r.returncode == 0, r.stderr
    out = open(paths[2], "rb").read()
    assert b"sky,prepared" in out and b"added" in out
    assert "sum_dtb %08X" % sum32(out) in r.stdout, r.stdout
    r = run("--dtb", "3", "--dtbo", "0", "-o", paths[2])
    assert r.returncode and "STOP" in r.stderr
print("prepare: ok")
