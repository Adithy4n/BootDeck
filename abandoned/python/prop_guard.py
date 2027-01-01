#!/usr/bin/env python3
"""The test ROM must never ask KeyMint to delete all keys: that would take the main ROM's keys too.
usage: prop_guard.py check|fix DIR
vold calls deleteAllKeys on blank metadata only if the property below is true (unset means false).
check refuses any value that is not false; fix rewrites it to false. Init scripts may not name it at all."""
import os, re, sys

PROP = b"ro.crypto.metadata_init_delete_all_keys.enabled"
FALSE = (b"false", b"0", b"n", b"no", b"off")
LINE = re.compile(rb"^([ \t]*" + re.escape(PROP) + rb"[ \t]*\??=)[ \t]*([^\r\n]*)", re.M)

def guard(top, fix=False):
    def fail(error):
        raise error
    for root, _, files in os.walk(top, onerror=fail):
        for name in files:
            path = os.path.join(root, name)
            # symlinks could point outside the image, at the running main ROM
            if os.path.islink(path) or not name.endswith((".prop", ".rc", "prop.default")):
                continue
            with open(path, "rb") as f:
                data = f.read()
            if PROP not in data:
                continue
            if name.endswith(".rc"):
                raise ValueError("an init script names %s: %s" % (PROP.decode(), path))
            bad = [m for m in LINE.finditer(data) if m.group(2).strip() not in FALSE]
            if not bad:
                continue
            if not fix:
                raise ValueError("%s would delete the main ROM's keys: %s" % (PROP.decode(), path))
            with open(path, "wb") as f:     # same inode: label and owner stay
                f.write(LINE.sub(rb"\1false", data))

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("check", "fix"):
        sys.exit(__doc__)
    try:
        guard(sys.argv[2], sys.argv[1] == "fix")
    except (OSError, ValueError) as e:
        sys.exit(f"STOP: {e}")
