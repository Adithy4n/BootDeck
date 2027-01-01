# Storage: what the loader found on sky, and how it reads

Measured on a sky phone on 2026-12-26. The steps that led here are in git. Never use these values on another chip.

## UFS
- CAP 0x1587031F (32 slots), VER 0x300 (UFSHCI 3.0), HCS 0x10F, HCE 1: ABL leaves the controller enabled.
- ABL leaves the chip powered down (mode 0x33): every read fails with sense key 2, NOT READY. START STOP UNIT (active) to the
  Device LUN 0xD0 wakes it (mode 0x11).
- The request list address changes between boots (0xFE92F000, 0xFE93B000, 0xFE933000): always read it, never hardcode it.
- LUNs 0-5 have a GPT, 4 KB blocks. LUN 0's last LBA is 0x01D457FF. 8 MB is read in 18 ms.

## SMMU
Stream 0x580 is matched by entry 2 and goes to context bank 2. That bank has translation off (SCTLR 0x0A9F00E0, bit 0 clear), so
IOVA = PA and our own buffers can be used. The loader refuses to read if the bank translates.

## How it reads
- As ufs.c of pipa_utils: ABL's request list, slot 31, then the doorbell. Buffers follow the loader's stack (`skytool patch-boot` reserves them).
- SCSI READ(10) only. The one command that changes anything is START STOP UNIT (power). No write command exists in the loader.
- A command without an answer in 1 s is cancelled (UTRLCLR), and the main ROM boots.

## Partitions (one sky phone)
| Partition | LUN | LBA | Blocks |
|---|---|---|---|
| cust | 0 | 0xA408 | 0x80000 |
| misc | 0 | 0x2008 | 0x100 |
| boot_a | 4 | 0x1EB86 | 0x8000 |
| dtbo_a | 4 | 0x26BCA | 0x1800 |
| vendor_boot_a | 4 | 0x2B70A | 0x6000 |

cust is ext4 (INCOMPAT 0x42, RO 0x7B). boot.img is 134217728 bytes, dtbo.img has 29 entries.
vendor_boot holds 11 device trees, packed without padding: the first is 0x64E97 bytes, not a multiple of 4.

## Tools
- `skytool vbinfo`: vendor_boot header and device trees.
- `skytool sum1mb`: compare with SUM 1MB on the eng loader's screen.
