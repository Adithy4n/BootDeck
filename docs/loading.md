# How the test ROM is loaded (loader v0.14)

## Flash time (main ROM: tools/sky_flash.sh or the app)
1. Take the test ROM's boot, vendor_boot, dtbo.
2. `skytool rom-dtb` builds rom.dtb: base tree from vendor_boot plus the matching overlay from dtbo. It may add
   reserved firmware memory, and trims vendor_boot and dtbo to the picked entry. boot.img is trimmed too.
3. Checksums go into boot.cfg; files are copied to cust.

## Boot time (loader, before the main ROM's kernel; only if rom is picked)
1. Load kernel, ramdisks and rom.dtb from cust into free memory; check sums.
2. Tree (loader/merge.c sky_fixup): the ROM's own tree. From ABL's tree it gets memory, ddr-regions, hypervisor,
   project-info, seeds, initrd, serial aliases, model, compatible, msm-id, board-id, bootargs, and the hardware
   values (qcom_scm, watchdog, timer, display scaler).
3. Cmdline: ABL's whole line, plus words from the test vendor_boot header that are not in it. The cmdline lives in
   vendor_boot on sky: the boot.img header cmdline is not read.
4. Bootconfig (loader/stub.c add_bootconfig): test vendor_boot's settings, then ABL's, skipping names the test ROM
   set. androidboot.init_fatal_reboot_target is removed; androidboot.sky_* lines are added.
   After sky_loader, sky_build and sky_tree come (read with `getprop | grep sky_`):
   sky_cmdline (words added to ABL's line), sky_bc_rom (settings from the test vendor_boot), sky_bc_abl (ABL's
   settings kept), sky_bc_replaced (names of ABL's settings the test ROM's replaced). No ABL values.
5. Bootconfig goes at the end of the ramdisk; jump to the test kernel with that tree.
A failed check boots the main ROM. No main ROM partition is written by this.

## Where the time went (v0.2, then v0.14)
- v0.14 turns the CPU's instruction cache on while the loader runs (the bootloader leaves it off), flushes by the real cache line size and
  copies 64 bytes a turn. What was set before is put back before any kernel starts. Not timed on a phone.
- Debug init: 10 steps with a 2 s sleep each, 20 s. Now 0.1 s each. Use the normal init when no log is needed.
- Loader: 8 s "Booting in" after the choice was made: now 2 s, and none for a one-time boot.
- Loader, at every boot, the main ROM's too: an 8 MB speed test and a 1 MB sum; for the test ROM also a comparison of the
  ramdisk with the main ROM's. Only the log used them: now in eng builds only.
- Sums and copies use 64-bit accesses (the MMU and caches are off, so each access goes to RAM). Not timed on a phone.
- Left: the menu's `timeout` in boot.cfg (5 s), and reading the kernel and ramdisks. Turning on the MMU and caches in the
  loader would help more, but is a risk of its own.

## Rules for a test entry
- Every entry needs its own tree. ABL's tree is never used to boot a test ROM.
- Hardware values are always copied from ABL's tree. Review them for 6.6: AGENTS.md.
- main.drop must exist and match its sum, but removes nothing.
- Files on cust are trimmed, and the tree may have extra reserved memory.
