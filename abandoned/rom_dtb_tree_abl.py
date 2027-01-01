# Removed from tools/rom_dtb.py: "tree abl" and "kernel other" detection. Reference only.

def kernel_line(kernel):
    """(major, minor) of a raw kernel Image."""
    m = re.search(rb"Linux version ([0-9]+)\.([0-9]+)\.", kernel)
    need(m, "no version string in the kernel")
    return int(m[1]), int(m[2])

def other_kernel(boot, release):
    """True if the ROM's kernel is on another line than the running one (boot.cfg "kernel other")."""
    from kernel_flash import raw_kernel
    ksize = struct.unpack_from("<I", boot, 8)[0]
    m = re.match(r"([0-9]+)\.([0-9]+)", release)
    need(m, "cannot read the running kernel's version")
    return kernel_line(raw_kernel(boot[4096:4096 + ksize])) != (int(m[1]), int(m[2]))

# in prepare(), when rom.conf said "tree abl":
#     os.remove(os.path.join(pre, "rom.dtb")); print("device tree: the main ROM's (tree abl)")
