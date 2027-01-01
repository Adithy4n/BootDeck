# BootDeck app
Built from the main repo with the "Build app" workflow, or "Build all" with `apk` ticked. Tick `release` for a release
APK, leave it off for a debug APK; which init goes in (normal or debug) is a separate choice. Both workflows include imgtool,
the ripper and lptools. The app needs root (su) and says on opening whether it has it.
sky/ and imgtool/ hold copies: after changing the originals run `sh app/sync.sh`.
Buttons, top to bottom: Loader status (Install loader is in the Loader window), ROM status, Choose ROM (also Add another and
Rename), Flash ROM, Boot once, Flash kernel, Format ROM data (type yes), Erase ROM (type yes). They work on the chosen ROM;
Format, Erase and Boot once ask which one if there are several. The menu has Timer and default ROM (the startup menu), Share logcat, Save logcat, Change init only, Magisk Manager, Boot logging and
Remove loader (type yes). Files are picked with the system file manager.
Flash ROM: pick the ROM's full OTA zip; files next to it are ignored. The app carries the init for 16,
16 QPR2, 17 and 17 QPR2 and picks one by the build ID in the ROM's boot.img ramdisk (the OTA metadata only if it has none).

The test ROM boots its own kernel, ramdisks, cmdline, bootconfig, DTB and DTBO. Flash ROM builds the device tree from
the ROM's vendor_boot and dtbo (the entry for this board) and stops, before deleting anything, if it cannot. A kernel
zip rebuilds it. Firmware, and the values the bootloader adds at each boot, still come from the phone.

Nothing of the main ROM's tree, cmdline or bootconfig is used. After a main ROM update, run Flash ROM again.

By hand only (`app.sh rom FOLDER`, one OTA zip in it), optional in the folder, with init-patched-<tag>: boot.img, vendor_boot.img, dtbo.img (used instead of the OTA's) and rom.conf:

    dtb 0             # only if the automatic pick fails: give both, counting in the ROM's images
    dtbo 1
    menu ask          # menu, timeout and default change boot.cfg
    timeout 5
    default main
**Flash kernel** writes a kernel zip to the test ROM only (docs/kernel-zip.md; based on AnyKernel3 by osm0sis). No phone result is recorded.
Credits: pipa_utils by domin746826 (GPL-3.0), sky-linux, AOSP.

**Format ROM data** wipes only the test ROM's userdata, metadata and misc and creates them blank. The ROM stays installed.
Format puts the filesystem from the ROM's fstab on metadata; the ROM formats userdata on its next boot.

The first Flash ROM prepares the test data itself. Later flashes keep it (dirty flash); Format wipes it; Erase removes everything of the test ROM.

**Change init only** replaces the init in the test boot.img on cust (pick the init file; its Android version is not
checked). **Remove loader** rewrites the active boot slot without the loader and keeps root and the test ROM; a loader
before v0.2 needs a stock boot.img with the same kernel in Download. No phone result is recorded for either button.
