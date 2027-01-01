#!/usr/bin/env python3
"""Check super images are raw; print size and SHA-256. Read-only.
system_dlkm is included if present, and required if the test fstab lists it."""
import hashlib, pathlib, sys
REQUIRED = ["system", "system_ext", "product", "vendor", "vendor_dlkm"]

def check(folder, fstab=None):
    folder = pathlib.Path(folder)
    names = list(REQUIRED)
    listed = fstab and any(l.split()[:1] == ["system_dlkm"]
                           for l in pathlib.Path(fstab).read_text().splitlines())
    if listed or (folder / "system_dlkm.img").is_file():
        names.append("system_dlkm")
    result = []
    for name in names:
        path = folder / f"{name}.img"
        if not path.is_file():
            raise SystemExit(f"missing: {path.name}")
        digest = hashlib.sha256()
        with path.open("rb") as f:
            block = f.read(1 << 20)
            if block.startswith(b"\x3a\xff\x26\xed"):
                raise SystemExit(f"{path.name} is sparse, run simg2img first")
            while block:
                digest.update(block)
                block = f.read(1 << 20)
        result.append((name, path.stat().st_size, digest.hexdigest()))
    return result

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit("usage: check_images.py IMAGE_DIR [TEST_FSTAB]")
    for row in check(*sys.argv[1:]):
        print(*row)
