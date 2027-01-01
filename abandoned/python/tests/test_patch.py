import struct, sys
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from patch_boot import patch, target, pad, STUB, STACK, EXIT
import pathlib
assert STUB == pathlib.Path("loader/stub.bin").read_bytes(), "patch_boot.py STUB is stale"
k = bytearray(9000); struct.pack_into("<I", k, 4, 0x14000000 | (0x1ffc >> 2)); k[56:60] = b"ARMd"
h = bytearray(4096); h[:8] = b"ANDROID!"
struct.pack_into("<II", h, 8, len(k), 100); struct.pack_into("<I", h, 40, 4)
rd = b"r" * 100
img = bytes(h) + bytes(k).ljust(pad(len(k)), b"\0") + rd.ljust(4096, b"\0") + bytes(1 << 20)     # room for any stub size
out = patch(img)
n = struct.unpack_from("<I", out, 8)[0]; nk = out[4096:4096 + n]
at = target(struct.unpack_from("<I", nk, 4)[0], 4)
assert at == pad(len(k)) and len(out) == len(img)
assert target(struct.unpack_from("<I", nk, at + EXIT)[0], at + EXIT) == 0x2000
assert n == at + len(STUB)
assert struct.unpack_from("<Q", nk, 16)[0] >= n + STACK
assert out[4096 + pad(n):][:100] == rd
assert nk[24:len(k)] == k[24:]
try:
    patch(out)
    raise AssertionError("patched twice")
except ValueError as e:
    assert "already patched" in str(e)
# data right after the boot contents must never be overwritten
try:
    patch(img[:-(1 << 20)] + b"AVB0" * 4096 * 8)
    raise AssertionError("overwrote data")
except ValueError as e:
    assert "overwrite" in str(e)
# an 8 second stub from the first version must be caught too
old = bytearray(k.ljust(pad(len(k)), b"\0")) + struct.pack("<I", 0xD53BE009) + bytes(36)
struct.pack_into("<I", old, 4, 0x14000000 | ((pad(len(k)) - 4) >> 2))
struct.pack_into("<I", h, 8, len(old))
try:
    patch(bytes(h) + bytes(old).ljust(pad(len(old)), b"\0") + rd.ljust(4096, b"\0"))
    raise AssertionError("patched over old stub")
except ValueError as e:
    assert "already patched" in str(e)
print("patch: ok")

# Android 17 QPR2 names the device initializer differently
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import patch_init
_old = "    block_dev_init_.InitDmDevice(path);\n"
assert patch_init.device_init_name(_old, "BlockDevInitializer block_dev_init_;") == _old
assert patch_init.device_init_name(_old, "FirstStageDeviceInitializer first_stage_dev_init_;") == \
    "    first_stage_dev_init_.InitDmDevice(path);\n"
