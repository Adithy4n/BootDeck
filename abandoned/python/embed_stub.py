#!/usr/bin/env python3
"""Put loader/stub.bin into the STUB block of patch_boot.py."""
import pathlib, re

here = pathlib.Path(__file__).parent
data = (here / "stub.bin").read_bytes().hex()
lines = "\n".join(f'    "{data[i:i + 72]}"' for i in range(0, len(data), 72)) + ")\n"
path = here / "patch_boot.py"
text, n = re.subn(r'STUB = bytes\.fromhex\(\n(?:    "[0-9a-f]*"\)?\n)+',
                  lambda m: "STUB = bytes.fromhex(\n" + lines, path.read_text())
if n != 1:
    raise SystemExit("STUB block not found in patch_boot.py")
path.write_text(text)
print("embedded", len(data) // 2, "bytes")
