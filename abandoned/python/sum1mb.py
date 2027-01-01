#!/usr/bin/env python3
"""Same number as the loader's SUM 1MB line."""
import struct, sys
with open(sys.argv[1], "rb") as f:
    print("%08X" % (sum(struct.unpack("<262144I", f.read(1 << 20))) & 0xffffffff))
