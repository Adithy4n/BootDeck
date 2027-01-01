#!/usr/bin/env python3
"""Map one piece of a block device with device-mapper, without loop devices or dmsetup.
usage: sky_dm.py create NAME DEVICE OFFSET SIZE [ro] | remove NAME   (bytes; root)"""
import errno, fcntl, os, struct, sys, time

CONTROL = "/dev/device-mapper"
CREATE, REMOVE, SUSPEND, LOAD = 0xC138FD03, 0xC138FD04, 0xC138FD06, 0xC138FD09
READONLY = 1
HEAD = struct.Struct("<3I2IIiIIIQ128s129s7s")     # struct dm_ioctl, 312 bytes
SPEC = struct.Struct("<QQiI16s")                  # struct dm_target_spec, 40 bytes

def message(name, flags=0, payload=b"", count=0):
    data = HEAD.pack(4, 0, 0, HEAD.size + len(payload), HEAD.size, count, 0, flags, 0, 0, 0,
                     name.encode(), b"", b"")
    return bytearray(data + payload)

def table(device, offset, size):
    """One linear target: the whole new device is `size` bytes of `device` from `offset`."""
    if offset % 512 or size % 512 or size <= 0:
        raise ValueError("offset and size must be whole sectors")
    params = ("%d:%d %d" % (os.major(device), os.minor(device), offset // 512)).encode() + b"\0"
    params += b"\0" * (-len(params) % 8)
    return SPEC.pack(0, size // 512, 0, SPEC.size + len(params), b"linear") + params

def call(number, buf):
    fd = os.open(CONTROL, os.O_RDWR)
    try:
        fcntl.ioctl(fd, number, buf, True)
    finally:
        os.close(fd)
    return buf

def remove(name):
    try:
        call(REMOVE, message(name))
    except OSError as e:
        if e.errno != errno.ENXIO:      # no such mapping: nothing to do
            raise

def create(name, path, offset, size, readonly):
    flags = READONLY if readonly else 0
    device = os.stat(path).st_rdev
    dev = HEAD.unpack_from(call(CREATE, message(name, flags)))[10]
    try:
        call(LOAD, message(name, flags, table(device, offset, size), 1))
        call(SUSPEND, message(name))                 # flags 0 = resume: the table goes live
        node = "/dev/block/dm-%d" % ((dev & 0xFF) | ((dev >> 12) & 0xFFF00))
        for _ in range(100):                         # ueventd makes the node
            if os.path.exists(node):
                return node
            time.sleep(0.1)
        raise OSError("%s did not appear" % node)
    except (OSError, ValueError):
        remove(name)
        raise

if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if a[:1] == ["create"] and len(a) in (5, 6):
            print(create(a[1], a[2], int(a[3]), int(a[4]), a[5:] == ["ro"]))
        elif a[:1] == ["remove"] and len(a) == 2:
            remove(a[1])
        else:
            sys.exit(__doc__)
    except (OSError, ValueError) as e:
        sys.exit("sky_dm: %s" % e)
