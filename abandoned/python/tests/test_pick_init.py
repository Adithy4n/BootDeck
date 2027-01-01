import os, subprocess, sys, tempfile, zipfile
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pick_init import boot_id, pick

def meta(build, sdk):
    return "post-build=Redmi/x/sky:16/%s/eng:user/release-keys\npost-sdk-level=%s\n" % (build, sdk)

for build, sdk, tag in (("BP2A.250605.031", 36, "16.0.0_r1"), ("BP4A.251205.006", 36, "16.0.0_r4"),
                        ("CP2A.260605.016", 37, "17.0.0_r1"), ("CP4A.261205.010", 37, "17.0.0_r2")):
    assert pick(meta(build, sdk)) == "android-" + tag
for bad in (meta("BP3A.250905.014", 36), meta("BP4A.251205.006", 37), "post-sdk-level=36\n", ""):
    try:
        pick(bad)
    except ValueError:
        continue
    raise AssertionError(bad)
with tempfile.TemporaryDirectory() as d:
    good, junk = os.path.join(d, "a.zip"), os.path.join(d, "b.zip")
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("META-INF/com/android/metadata", meta("BP4A.251205.006", 36))
    open(junk, "wb").write(b"junk")
    run = lambda p: subprocess.run([sys.executable, "-B", "abandoned/python/pick_init.py", p], capture_output=True, text=True)
    assert run(good).stdout == "android-16.0.0_r4\n"
    assert run(junk).returncode and "STOP" in run(junk).stderr
# a ROM that reports the stock Android 15 fingerprint: the boot ramdisk decides
import struct, patch_ramdisk as rd
def boot(prop):
    name = rd.PROP_FILE + b"\0"
    f = [0, 0o100644, 0, 0, 1, 0, len(prop), 0, 0, 0, 0, len(name), 0]
    cpio = b"070701" + b"".join(b"%08X" % v for v in f) + name
    cpio += bytes(rd.pad(len(cpio), 4) - len(cpio)) + prop + bytes(rd.pad(len(prop), 4) - len(prop))
    ram = rd.lz4_pack(cpio)
    head = bytearray(rd.PAGE)
    head[:8] = b"ANDROID!"
    struct.pack_into("<II", head, 8, 0, len(ram))
    struct.pack_into("<I", head, 40, 4)
    return bytes(head) + ram
spoof = meta("AQ3A.240912.001", 37)
real = boot_id(boot(b"ro.bootimage.build.id=CP2A.260605.016\n"))
assert real == "CP2A.260605.016" and pick(spoof, real) == "android-17.0.0_r1"
assert boot_id(boot(b"ro.x=1\n")) is None
for bad in ((spoof, None), (spoof, "ZZ9A.000000.000"), (meta("AQ3A.240912.001", 36), real)):
    try:
        pick(*bad)
    except ValueError:
        continue
    raise AssertionError(bad)
print("pick_init: ok")
