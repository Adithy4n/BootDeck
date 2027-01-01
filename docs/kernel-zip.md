# Kernel zip (test ROM only)

Based on [AnyKernel3](https://github.com/osm0sis/AnyKernel3) by **osm0sis @ xda-developers**: the script
name, command names and zip layout follow it. No AnyKernel3 code or binaries are included.

The zip has `anykernel.sh` and its files at the root. Nothing else is read: `META-INF` (with its `update-binary`) and `tools/` are ignored. The script is **read, never run**, so a zip cannot
write a real partition. A line that is not in this page stops the flash before anything is written.

## Example

    properties() { '
    kernel.string=My sky kernel
    do.devicecheck=1
    device.name1=sky
    '; }
    ui_print "Flashing";
    flash_boot;                                  # new kernel inside the cust boot.img
    flash_dtbo;
    flash_dlkm;                                  # dlkm ramdisk inside vendor_boot
    flash_dtb;                                   # dtb inside vendor_boot
    flash_generic vendor_dlkm;                   # in the test super
    flash_generic system_dlkm;

## Commands

| Command | Writes | Default file |
|---|---|---|
| `flash_boot` | kernel inside cust boot.img | Image, Image.gz or Image.lz4 |
| `flash_kernel [file]` (sky) | the same, with a file name | as above |
| `flash_generic boot [file]` | whole cust boot.img | boot.img |
| `flash_dtbo [file]` or `flash_generic dtbo [file]` | cust dtbo.img | dtbo.img |
| `flash_dlkm [file]` (sky) | dlkm ramdisk in cust vendor_boot (cpio, plain or lz4 legacy) | dlkm.cpio |
| `flash_dtb [file]` (sky) | dtb in cust vendor_boot | dtb |
| `flash_generic vendor_boot [file]` | whole cust vendor_boot.img | vendor_boot.img |
| `flash_generic vendor_dlkm [file]` | partition in the test super (raw erofs or ext4) | vendor_dlkm.img |
| `flash_generic system_dlkm [file]` | partition in the test super | system_dlkm.img |
| `remove_dlkm vendor_dlkm` or `system_dlkm` (sky) | removes it and its fstab lines | |
| `write_boot` | `flash_boot`, dtb, dlkm, dtbo and both dlkm partitions, for each file in the zip | |
| `ui_print "text"` | prints | |
| `abort "text"` | stops the flash | |

`dump_boot`, `split_boot`, `unpack_ramdisk`, `repack_ramdisk`, `. tools/ak3-core.sh`, `block=`,
`is_slot_device=`, `ramdisk_compression=`, `patch_vbmeta_flag=` (also in capitals), `reset_ak`, `boot_attributes()` and the same
for the other partitions are accepted and do nothing: the kernel always goes to the chosen ROM.

## Differences from AnyKernel3

- Not supported: shell (`if`, variables, pipes), ramdisk and file edits (`replace_string`, `insert_line`,
  `patch_cmdline` and the others), modules, `Image.gz-dtb`. Many existing AK3 zips need their script trimmed.
- Order in the script does not matter: whole images are applied first, then the parts on top.
- `boot` and `vendor_boot` are only replaced whole by `flash_generic`, never by `write_boot`.
- A whole boot.img without the patched init gets the init from the current test boot.img. Use a boot.img
  of the same Android version.
- A whole vendor_boot needs one dlkm ramdisk. `androidboot.init_fatal_reboot_target` is removed from it.

## From inside the dualbooted ROM: BootDeck Kernel

A small app of its own (artifact `bootdeck-kernel-*`, `skytool kernel-inside`). Install it in the dualbooted ROM, which must be rooted, and flash
the same zips to that ROM. Kernel and dlkm ramdisk go to its files on cust. `vendor_dlkm` and `system_dlkm` are written into the ROM's own super
image, if they fit in the partition that is there. `dtb`, `dtbo`, whole images and `remove_dlkm` need BootDeck in the main ROM. The old files
are saved first and put back if a write fails. Restart afterwards. No phone result is recorded.

A ROM rooted with our Magisk stays rooted, and "Undo root" still works after a kernel flash.

## Running it

From the MAIN ROM: the app's **Flash kernel**.

- Writes only `cust` (roms/test1, boot.cfg sums) and the test super.
- Old cust files are saved in Download/sky_kernel_backup (_NAME for ROMs after the first). The old test super is not saved.
- Changing a dlkm partition rebuilds the whole test super: keep about twice its size plus 8 GiB free.
- "Flash ROM" afterwards replaces the flashed files with the OTA's.
- The tree and main.drop are rebuilt when images change. Without the merge tool run tools/sky_flash.sh.
