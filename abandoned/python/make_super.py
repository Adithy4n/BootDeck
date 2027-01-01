#!/usr/bin/env python3
"""Build (with --run) or print the lpmake command for a slot-_a-only test super, from whatever images exist.
usage: make_super.py [--run] IMAGE_DIR OUTPUT   (images: system.img, vendor.img, ...; raw, not sparse)
Not tested with a real lpmake or on the device."""
import os, shlex, subprocess, sys

NAMES = ("system", "system_ext", "product", "vendor", "vendor_dlkm", "system_dlkm", "odm", "odm_dlkm")
MIB = 1 << 20

def command(folder, output):
    parts = []
    for name in NAMES:
        path = os.path.join(folder, name + ".img")
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            if f.read(4) == b"\x3a\xff\x26\xed":
                raise ValueError(f"{path} is sparse; run simg2img first")
        size = (os.path.getsize(path) + 4095) // 4096 * 4096
        parts.append((name + "_a", path, size))
    if not {"system_a", "vendor_a"} <= {p[0] for p in parts}:
        raise ValueError("system.img and vendor.img are required")
    group = sum((s + MIB - 1) // MIB * MIB for _, _, s in parts)
    cmd = ["lpmake", "--metadata-size", "65536", "--metadata-slots", "2",
           "--device", f"super:{group + 8 * MIB}", "--group", f"test_a:{group}"]
    for name, path, size in parts:
        cmd += ["--partition", f"{name}:readonly:{size}:test_a", "--image", f"{name}={path}"]
    return cmd + ["--output", output]

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--run"]
    if len(args) != 2:
        sys.exit(__doc__)
    cmd = command(*args)
    print(shlex.join(cmd))
    if "--run" in sys.argv:
        if os.path.exists(args[1]):
            sys.exit(args[1] + " exists; not overwriting")
        subprocess.run(cmd, check=True)
