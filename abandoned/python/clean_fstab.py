#!/usr/bin/env python3
"""Write a test-ROM copy of an fstab without formattable/avb flags. Encryption flags are kept."""
import sys

def clean(text):
    out = []
    for line in text.splitlines():
        f = line.split()
        if len(f) == 5 and not line.lstrip().startswith("#"):
            flags = [x for x in f[4].split(",")
                     if x.split("=")[0] not in ("formattable", "avb", "avb_keys")]
            f[4] = ",".join(flags) or "defaults"
            line = " ".join(f)
        out.append(line)
    return "\n".join(out) + "\n"

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] == sys.argv[2]:
        sys.exit("usage: clean_fstab.py INPUT OUTPUT (must differ)")
    with open(sys.argv[1]) as i:
        data = clean(i.read())
    with open(sys.argv[2], "x") as o:
        o.write(data)
