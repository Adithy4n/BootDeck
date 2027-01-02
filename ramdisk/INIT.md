# The patched init
First-stage init from AOSP with `skytool patch-init` applied (skytool/src/init_patch.rs, src/init/). Where this page and the code differ, the code
is right. Seen on sky: first stage works with a 5.10 and a 6.6.166 ROM. What is still open: AGENTS.md.

build-init.yml builds it for Android 16, 16 QPR2, 17 and 17 QPR2. The app picks one by the ROM's build ID (`skytool pick-init`);
of a double ID (AOSPA: CQ2A...-CP2A...) the part it knows counts.

## Images (imgtool, /data/gsi/test/NAME). No repartitioning.
- super: one raw image holding the ROM's logical partitions.
- metadata and userdata: separate images.

## Boot
1. Read androidboot.sky_loader (the ROM's name) from the bootconfig, or from the command line on pipa.
2. Mount the real /metadata read-only, without replaying the journal.
3. Read /metadata/gsi/test/NAME/lp_metadata, map the images on the raw userdata device, and unmount the real /metadata.
4. Treat the mapped super image as super. Never read or fall back to the real one.
5. Mount the ROM's own metadata as /metadata and its userdata as /data.
6. Any failure: reboot. Never mount the real userdata or metadata as the ROM's own.

## super
- A partition table, then each partition's data. Slot _a only, with the _a names: patch-init renames them in memory to the active slot.
- Every partition keeps the filesystem the ROM ships. Only vendor is changed (fstab, labels), and it stays in its own type.
- The changed vendor no longer matches its verity hashes: avb and avb_keys are dropped from the fstab, formattable too.
- fileencryption, metadata_encryption and keydirectory stay.

## How it gets there
- Flash ROM does all of it on the phone from a full OTA (`skytool sky-rip`). `skytool kernel-flash` rebuilds super with lpunpack and lpmake
  when a kernel zip changes a dlkm partition (docs/kernel-zip.md).
- By hand, on a PC: `skytool make-super --run rom_out super.img` (needs lpmake), and
  `skytool patch-ramdisk boot.img patched_init boot_test.img`. Copy the result to cust as boot.img of that ROM. Never flash it to a partition.

Changing only the fstab is not enough: init needs a real block device for super. The DSU path uses the real /metadata and falls back to a normal boot.
