#!/usr/bin/env python3
"""merge_dt --abl-hw with small fake trees; builds merge_dt with cc. No phone."""
import os, subprocess, sys, tempfile
sys.dont_write_bytecode = True
sys.path[:0] = ["abandoned/python"]
exec(open("tests/test_rom_dtb.py").read().split("def stops")[0])     # the builders only
import prepare_dtb

def tree(on, version):
    return dtb(("", {}, [("soc", {}, [("timer", {"always-on": b""} if on else {}, []),
        ("qcom,wdt@17410000", {"status": version}, [])])]))

with tempfile.TemporaryDirectory() as t:
    tool = prepare_dtb.build(t)
    abl, own = t + "/abl", t + "/own"
    open(abl, "wb").write(tree(True, b"disabled\0"))
    open(own, "wb").write(tree(False, b"okay\0"))
    run = lambda: subprocess.run([tool, "--abl-hw", abl, own], capture_output=True, text=True)
    r = run()
    assert r.returncode == 0 and "differed: 2" in r.stdout, r
    r = run()
    assert r.returncode == 0 and "differed: 0" in r.stdout, r
    open(own, "wb").write(b"junk")
    assert run().returncode != 0 and open(own, "rb").read() == b"junk"
print("abl_hw: ok")
