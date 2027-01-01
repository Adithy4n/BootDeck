"""Zip only the standard modules the app's scripts import. Run with the same Python version as built."""
import os, py_compile, subprocess, sys, tempfile, zipfile

scripts, out = sys.argv[1], sys.argv[2]
code = """
import sys
sys.path.insert(0, sys.argv[1])
import patch_boot, check, sums, sky_rip, sky_fstab, vendor_fix, strip_bootconfig, kernel_flash, make_super, rom_fstab, rom_dtb, trim_dt, pick_init, unloader
import encodings.aliases, encodings.utf_8, encodings.latin_1, encodings.ascii, encodings.cp437
# Android builds of 3.13 import this at startup; a PC never does, so name it here.
import _android_support
for n, m in list(sys.modules.items()):
    f = getattr(m, "__file__", None)
    if f and f.endswith(".py") and not f.startswith(sys.argv[1]) and n != "__main__":
        print(f, n.replace(".", "/") + ("/__init__" if hasattr(m, "__path__") else ""), sep="\\t")
"""
found = subprocess.run([sys.executable, "-S", "-B", "-c", code, os.path.abspath(scripts)],
                       check=True, capture_output=True, text=True).stdout.split("\n")
with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z, tempfile.TemporaryDirectory() as t:
    for i, line in enumerate(filter(None, found)):
        src, name = line.split("\t")
        pyc = py_compile.compile(src, cfile=os.path.join(t, str(i)), optimize=2, doraise=True)
        z.write(pyc, name + ".pyc")
