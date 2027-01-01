#!/usr/bin/env python3
"""Print the AOSP tag of the first-stage init a ROM needs, read from its OTA zip.
usage: pick_init.py OTA.zip [boot.img]
Uses the build ID in the boot ramdisk's build.prop (ro.bootimage.build.id). Without one, the ID in post-build:
many ROMs report the stock fingerprint there, so that is only the fallback."""
import os, re, struct, sys, zipfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path += [here, os.path.join(here, "..", "ramdisk")]   # app: same folder; repo: ramdisk/
import patch_ramdisk as rd

# first four letters of the build ID: (tag, SDK level)
TAGS = {"BP2A": ("android-16.0.0_r1", 36), "BP4A": ("android-16.0.0_r4", 36),
        "CP2A": ("android-17.0.0_r1", 37), "CP4A": ("android-17.0.0_r2", 37)}

def boot_id(img):
    """Build ID from the boot ramdisk, or None if it names none."""
    if len(img) < rd.PAGE or img[:8] != b"ANDROID!" or struct.unpack_from("<I", img, 40)[0] != 4:
        raise ValueError("not a v4 boot image")
    ksize, rsize = struct.unpack_from("<II", img, 8)
    start = rd.PAGE + rd.pad(ksize, rd.PAGE)
    ids = []
    def look(text):
        ids.extend(re.findall(rb"^ro\.bootimage\.build\.id=(\S+)", text, re.M))
        return text
    rd.rewrite(rd.lz4_unpack(img[start:start + rsize]), rd.PROP_FILE, look)
    return ids[-1].decode() if ids else None

def pick(text, ramdisk_id=None):
    meta = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    if ramdisk_id:
        build = re.match(r"([A-Z0-9]{4})\.", ramdisk_id)
    else:
        build = re.search(r":[^/:]+/([A-Z0-9]{4})\.\d{6}\.\d{3}", meta.get("post-build", ""))
    if not build:
        raise ValueError("no build ID in the ROM")
    where = "boot ramdisk" if ramdisk_id else "OTA metadata"
    if build.group(1) not in TAGS:
        raise ValueError("no init for build %s (from the %s)" % (ramdisk_id or build.group(1), where))
    tag, sdk = TAGS[build.group(1)]
    if meta.get("post-sdk-level", "").strip() != str(sdk):
        raise ValueError("build ID (%s) and SDK level of the ROM do not agree" % where)
    return tag

if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    try:
        ramdisk_id = None
        if len(sys.argv) == 3:
            with open(sys.argv[2], "rb") as f:
                ramdisk_id = boot_id(f.read())
        with zipfile.ZipFile(sys.argv[1]) as z:
            print(pick(z.read("META-INF/com/android/metadata").decode(), ramdisk_id))
    except (ValueError, KeyError, OSError, struct.error, zipfile.BadZipFile) as e:
        sys.exit("STOP: %s" % e)
