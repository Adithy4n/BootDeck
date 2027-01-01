#!/usr/bin/env python3
"""Make a test ROM fstab. usage: sky_fstab.py IN OUT
userdata, metadata and misc move to the test images; avb is dropped; formattable is kept
only on the test userdata and metadata."""
import re, sys

def convert(text):
    out, seen = [], set()
    for line in text.splitlines():
        f = line.split()
        if len(f) < 5 or f[0].startswith("#"):
            out.append(line)
            continue
        m = re.fullmatch(r"/dev/block/(?:\S*/)?by-name/(userdata|metadata|misc)", f[0])
        if m:
            # vold creates its own dm device "userdata" on top of the image: the image needs another name
            f[0] = "/dev/block/mapper/" + ("userdata_sky" if m.group(1) == "userdata" else m.group(1))
            seen.add(m.group(1))
        keep = m and m.group(1) != "misc"
        flags = [x for x in f[4].split(",")
                 if x.split("=")[0] not in ("avb", "avb_keys") and (keep or x != "formattable")]
        f[4] = ",".join(flags) or "defaults"
        out.append(" ".join(f))
    missing = {"userdata", "metadata", "misc"} - seen
    if missing:
        raise ValueError("fstab has no by-name entry for: " + ", ".join(sorted(missing)))
    return "\n".join(out) + "\n"

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        result = convert(open(sys.argv[1]).read())
    except (OSError, ValueError) as e:
        sys.exit(f"sky_fstab: {e}")
    open(sys.argv[2], "w").write(result)
