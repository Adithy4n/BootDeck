# Abandoned: from tests/mkfixtures.py. Not run.
# "boot the test ROM once": /multiboot/once as tools/boot_once.sh writes it
T = "0123456789abcdef0123456789abcdef"
AT, SIZE = 0xc3000000, 0x200000
for name, text in (
        ("good", "SKYONCE1 %d %d %s\n" % (AT, SIZE, T)),
        ("badhex", "SKYONCE1 %d %d %s\n" % (AT, SIZE, T.upper())),
        ("short", "SKYONCE1 %d %d %s\n" % (AT, SIZE, T[:-2])),
        ("magic", "SKYONCE9 %d %d %s\n" % (AT, SIZE, T)),
        ("huge", "SKYONCE1 %d %d %s\n" % (AT, 0x800000, T)),
        ("outside", "SKYONCE1 %d %d %s\n" % (0x200000000, SIZE, T)),
        ("reserved", "SKYONCE1 %d %d %s\n" % (0xc0000000, SIZE, T)),
        ("unaligned", "SKYONCE1 %d %d %s\n" % (AT + 4, SIZE, T)),
        ("wrap", "SKYONCE1 %d %d %s\n" % (999999999999, SIZE, T))):
    write("multiboot/once", text.encode())
    if os.path.exists(out + "/cust_once_" + name + ".img"):
        os.remove(out + "/cust_once_" + name + ".img")
    subprocess.run(["mkfs.ext4", "-q", "-b", "4096", "-d", tree, out + "/cust_once_" + name + ".img", "64M"], check=True)
os.remove(tree + "/multiboot/once")
