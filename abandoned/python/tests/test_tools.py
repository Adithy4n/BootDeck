import pathlib, sys, tempfile
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from clean_fstab import clean
from check_images import check, REQUIRED as NAMES
r = clean("/dev/x /data f2fs noatime wait,formattable,fileencryption=a,avb=vbmeta\n")
assert "formattable" not in r and "avb" not in r and "fileencryption=a" in r
with tempfile.TemporaryDirectory() as d:
    for n in NAMES: (pathlib.Path(d) / f"{n}.img").write_bytes(b"test")
    assert len(check(d)) == 5
    (pathlib.Path(d) / "fstab").write_text("system_dlkm /system_dlkm ext4 ro wait,logical\n")
    try: check(d, d + "/fstab"); raise AssertionError("should require system_dlkm")
    except SystemExit: pass
    (pathlib.Path(d) / "system_dlkm.img").write_bytes(b"test")
    assert len(check(d)) == 6
import struct
from rom_info import info
b = bytearray(64); b[:8] = b"ANDROID!"
struct.pack_into("<I", b, 16, (15 << 25) | (26 << 4) | 3); struct.pack_into("<I", b, 40, 4)
assert info(bytes(b)) == (15, "2026-03")
print("tools: ok")
