# Porting guide

The only porting document: method, lock screen hardware, and the facts about each phone. The shared code never names a phone.

| Phone | State |
|---|---|
| sky (SM4450) | working (owner, 2027-01-01) |
| pipa (SM8250, Xiaomi Pad 6) | working (owner, 2027-01-01) |

## Lock screen hardware (read before any test boot)
On sky, a test boot was followed by the main ROM rejecting the correct password, and data had to be wiped.
The cause is NOT proven. Both ROMs use the same secure hardware:
- **Gatekeeper:** a fresh test /data can make gatekeeperd delete ALL users. The patched boot ramdisk now sets
  `ro.gsid.image_running=1`, which skips that and offsets the test ROM's user IDs.
- **Weaver:** shared slots the property does NOT protect. Protection is NOT applied; not needed for sky (owner). Another phone: see "Weaver" below.

Check your phone (main ROM, root): `ls /data/system_de/0/spblob/ | grep weaver`. A .weaver file means Weaver is used.

**Do you have to turn off encryption? No.** Do not format or change encryption. Weaver protects the lock
screen secret; it is not disk encryption, and turning encryption off would not protect the slots. Removing the
PIN is not a fix either: AOSP's Weaver test notes that Android 14 and later always use at least one slot.

This has not been tested on a phone. Back up first, and never accept a wipe prompt.

The same ramdisk also sets `persist.sys.disable_rescue=true` (not verified on Android 16).

## Before you start
Unlocked bootloader, root, a PC with fastboot, backups of boot, vendor_boot, dtbo, vbmeta, cust and data.
Needed layout: header v4 with bootconfig (sky) or v3 (pipa), raw (uncompressed) ARM64 kernel, a spare ext4 partition (sky: cust).

## Order used on sky (never skip)
1. Collect device facts: `skytool vbinfo`, `skytool rom-info`, `skytool rom-fstab`, the phone's dts. Record them here, like "Facts: sky".
2. 8 s delay stub, then stock kernel (proves the loader runs).
3. Draw on the splash framebuffer.
4. Buttons: Volume Up (GPIO), Volume Down and Power (PMIC PON over SPMI).
5. UFS probe, then SMMU state, then ONE read-only read. See docs/storage.md (UFS was powered down).
6. Read GPT, ext4 on cust, boot.cfg.
7. Boot stock copies from cust with their own tree (getprop ro.boot.sky_loader).
8. Cmdline and bootconfig: see loading.md (ABL's whole line is kept; main.drop is not applied).
9. Patched init with the test super and userdata (ramdisk/INIT.md). On sky a 6.6.166 ROM got through first stage.

## Adding a device
The shared code never names a phone. What differs is in:

| Where | What |
|---|---|
| devices/NAME/loader.h | addresses and switches; loader/device.h lists the switches |
| docs/PORTING.md | a "Facts: NAME" section: the facts, and where they come from |
| devices/NAME/stub.bin | built by `DEVICE=NAME sh loader/build_stub.sh`, not kept in the repo |
| skytool/src/device.rs | name and boot header version |
| .github/workflows/build-{all,app,loader,skytool}.yml | the `device` choice |
| tools/*.sh, app/sky/app.sh | the `sky\|pipa` checks (then `sh app/sync.sh`) |

The boot header version tells the loaders apart. Two phones with the same one need another way: change `of_boot` first.
tests/test_wiring.sh fails if these lists do not agree.

## Values to find (never reuse them on another chip)
| Value | sky | pipa | Find it in |
|---|---|---|---|
| Framebuffer | 0xB8000000, 1080 x 2460 | 0x9C000000, 1800 x 2880 | splash reserved-memory node, panel |
| UFS | 0x01D84000, SMMU stream 0x580 | 0x01D84000, no SMMU | ufshc node |
| SMMU | 0x15000000 | not used | apps-smmu node |
| Volume Up | 0x0F135004 bit 0 (GPIO 53) | PMIC peripheral 0xC5 bit 0 | gpio-keys, TLMM or PMIC GPIO |
| SPMI | 0x0C42D000, 0x0C400000, 0x0C440000 | 0x0C40A000, 0x0C440000, 0x0E600000 | spmi node (v5 and v7 only) |
| PON | peripheral 0x13, bits 6 and 7 | peripheral 0x08, bits 1 and 0 | PMIC PON node |
| RAM range | 0x80000000-0x900000000 | the same (loader/stub.c); not checked on a pipa | /memory, reserved-memory |
| Partitions | cust, boot, vendor_boot, dtbo, misc | the same names; not checked on a pipa | GPT |
| Firmware values copied from ABL | loader/merge.c | the same, without the driver settings | compare ABL's live tree with yours |

The menu fills the panel: set `FB_W` and `FB_H` (held upright), and `UI_NUM` / `UI_DEN` for how much larger it is drawn (sky 1/1,
pipa 6/5). The build stops if the layout does not fit.

Also check every script for /roms/test1 and cust.

## Build
sh loader/build_stub.sh && sh tests/run.sh
Patch the ORIGINAL boot.img with `skytool patch-boot` (build skytool after the stub). Restore: fastboot flash boot_a boot.img
(use your slot).

## Flash and check
Once the device is added, build the app and use it: **Boot loader > Install loader**, then **Flash ROM**. The app builds the ROM's tree,
writes the checksums, saves a backup of the boot slot in Download and compares after writing. Restart only after it reports success.
Keep the unpatched boot.img on a PC.

Step 7 above (stock copies) has no button: use `tools/sky_flash.sh current`, usage at the top of the script.

Is the loader or the ROM installed? Tap **Boot loader** or **Dualbooted ROM** in the app. What booted, from a PC (the shell needs root):

    adb shell "su -c 'getprop | grep sky_'"
    adb shell "su -c 'grep sky_ /proc/bootconfig'"    # header v4; on v3 they are in /proc/cmdline

- `sky_loader=NAME`: booted from cust. `sky_tree=own`: with its own tree. `sky_log=REASON`: why it fell back (not saved on pipa).
- Nothing: note the last screen. If a ROM on cust cannot start, the reason is on the screen for 20 s.

IDs of the phone (no serial number in these):

    adb shell "su -c 'cd /sys/devices/soc0; grep . soc_id revision hw_platform platform_version platform_subtype_id'"


"patched image would overwrite data after the boot contents": the loader needs the space right after the boot contents. The app makes
room itself: it moves the boot signature and the vbmeta up by 1 MiB, also if a smaller image (64 MB GKI) was flashed to a larger slot.
If it still stops, the message names what is there. "unknown data" with "no AVB footer": nothing says what it is, so flash the stock
boot.img, root it again if needed, and install once more. By hand: `skytool fit-boot boot.img fit.img PARTITION_BYTES`, then patch fit.img.

### Boot logs: why a ROM does not start
1. Menu > Advanced > Boot logging, tick, Apply. No reflash; also for user builds. If the ROM is rooted, undo root first and root it again after.
2. Boot the ROM. If it hangs, force a restart and pick the main ROM.
3. Menu > Logs > Save boot logs (zip). Without a log it says so: Flash ROM deletes the old ones. Serial numbers and the like are masked.
4. Turn logging off again when done.

- The log has the test boot's cmdline and bootconfig, then the kernel log with init's "sky:" errors. prevboot.log is the boot before.
  lastlogcat.log and prevlogcat.log hold logcat. About 10 minutes, at most 10 MB each.
- Writing starts once the storage driver is loaded. A failure before that leaves no new file.
- "sky: step 1" to "sky: step 10": the last one shows where a freeze happened.

## Sharing
Keep licence files (third_party/ has GPL code). Remove serialno and cpuid from any bootconfig or photo.

## Another ROM
See docs/test-rom.md. First-stage init must match the ROM's Android version.

## Weaver (not needed for sky, owner 2026-12-31)
Weaver is a set of secure hardware slots some phones use for the lock screen. Both ROMs would share them.
The test ROM has its own /metadata, so it cannot see the main ROM's slots and could overwrite one. The result
could be a main ROM that rejects the correct password. ro.gsid.image_running=1 does not prevent this.

The cause of the 2026-12-29 main ROM lockout is not proven, and Weaver was one possible cause.

### Can it be patched?
Yes. The old patch (abandoned/weaver.patch, for the former Python tools) edited the test vendor: it removed Weaver from the VINTF manifest and the init services, so the
test ROM's lock screen used gatekeeper and never touched the shared slots. It was written for tools/vendor_fix.py
and tools/prop_guard.py, which are gone. The same logic has to be written in skytool (vendor_fix in
skytool/src/port.rs, prop_guard in skytool/src/tools.rs) and compiled. Not done.

### How to check (main ROM, root, with a PIN set)
    ls /data/system_de/0/spblob/ | grep weaver
    grep -rl android.hardware.weaver /vendor/etc/vintf /odm/etc/vintf
A .weaver file means the lock screen uses it. The second command shows if the phone lists the service.
Run it again on another phone, ROM or firmware. If a phone uses Weaver, do not test boot until the patch is ported.

### What the old patch did
While writing the test ROM, it removed Weaver from the test vendor's VINTF manifest and init services, and
printed "removed Weaver from the test vendor: ..." for each file changed. It stopped if another test partition
declared Weaver, or if Weaver came in an APEX named after it. No such line means nothing was found in vendor.
The test ROM's lock screen then used gatekeeper. Not tested on a phone.

## Facts: sky
- Active slot _a, unlocked (verifiedbootstate orange). Android 16, patch 2026-09-01, kernel 5.10.260.
- Metadata encryption on. /data is f2fs (108 GiB, 75 free). /metadata ext4, 10 MB, ~9 free.
- cust: sda8, 2 GiB, not mounted; no /cust directory. Owner formatted it as ext4 (UUID e4e0b9e6-5f14-454e-ab58-2120b97c5370).
- cust after format: 1.8G filesystem, 558M free on 2026-12-26. Holds Fox*/ folders and crDroidAndroid-16.0-20260923-sky-v12.12.zip (1.3G).
- Separate recovery_a / recovery_b partitions exist.
- boot v4: raw ARM64 kernel (47.3 MB), lz4 ramdisk with first-stage /init.
- vendor_boot v4: fstab at first_stage_ramdisk/fstab.default, plus a dlkm ramdisk.
- Logical partitions in fstab: system, system_ext, product, vendor, vendor_dlkm.
- bootconfig: dtb_idx=8, dtbo_idx=27.
- init_fatal_reboot_target=recovery: set in vendor_boot's bootconfig; strip it from the test copy only.
- Seen by the loader before Linux (from a photo of the screen, 2026-12-26):
  SPMI arbiter version 0x70000001 (v7). UFS (0x1d84000): CAP 0x1587031F, VER 0x00000300 (UFSHCI 3.0),
  HCS 0x0000010F (device present, request lists ready), HCE 0x00000001 (controller left enabled by ABL).
- UFS request list left at 0xFE92F000 (device address). apps_smmu: stream 0x580, SMR 2, S2CR 0x2
  (context bank 2). That bank has translation off (SCTLR 0x0A9F00E0), so IOVA = PA.
  The list address changes between boots (FE92F000, FE93B000, FE933000). Details: docs/storage.md.
- Read by the loader on the device: EL1, SCTLR_EL1 0x30D00808. DT model "Qualcomm Technologies, Inc. Ravelin QRD".
  Splash 0xB8000000 + 0x2B00000. That boot: DT (x0) 0xB6A55000, initrd 0xB6C56000-0xB7FFEBF4,
  loader buffers 0xAAD2C000. Bootconfig (664 bytes, checksum OK): slot _a, dtb_idx 8, dtbo_idx 27, orange.
- RAM from the DT: 0x80000000+0x68E00000, 0xE9500000+0, 0xF1300000+0x0ED00000, 0x800000000+0x3FD00000.

## Facts: pipa
Everything here was read from ROM images and device trees or tested on a PC.

No device tree is kept in this repo: the flasher takes it from the ROM being installed. These are the facts it relies on.

### IDs

| | Value | Where |
|---|---|---|
| `ro.product.device` | `pipa` | checked by every script and by skytool |
| `qcom,msm-id` | `0x164 0x20001` (356, kona v2.1) | base DTB. The 4.19 ROM also has v2 (`0x20000`) and v1 (`0x10000`) |
| `qcom,board-id` | base DTB `0 0`, pipa overlay `0x34 0` (52) | the overlay has **no** msm-id |
| DTB and overlay in use | `androidboot.dtb_idx`, `androidboot.dtbo_idx` | expected on `/proc/cmdline`; not read from a pipa. If missing: `dtb` and `dtbo` in rom.conf |

### Boot images

| | 4.19 ROM (Axion 1.3, Android 15) | 6.12 ROM (Bliss 20.2, Android 17) |
|---|---|---|
| boot, vendor_boot header | v3, 4096 pages | v3, 4096 pages |
| init_boot, bootconfig | none | none |
| kernel | raw, text offset `0x80000`, branch in word 0 | raw, text offset 0, branch in word 1 |
| ramdisks | gzip, no build.prop in the boot one | same |
| DTBs / overlays | 3 / 13 (pipa is overlay 9) | 1 / 1 |
| partition sizes | boot 192 MB, vendor_boot 96 MB, dtbo 32 MB | same images |
| init | Android 15: not supported | android-17.0.0_r1 |

The 6.18 tree (`xylobium-6.18-pipa`) gives the same msm-id and board-id. No 6.18 ROM was looked at.

### Loader (`DEVICE=pipa sh loader/build_stub.sh`, writes devices/pipa/stub.bin)

Addresses are in devices/pipa/loader.h. They agree with the 4.19 tree and
pipa_utils (teto_bootloader).

| | |
|---|---|
| screen | `0x9c000000`, 1800 x 2880, 32 bit. The menu uses all of it, drawn 6/5 as large as on sky |
| UFS | `0x01d84000`, read only. No SMMU in front of it, and the SMMU is not touched |
| SPMI arbiter v5 | core `0x0c440000`, observer `0x0e600000`, config `0x0c40a000` |
| Power, Volume Down | PM8150 PON, peripheral `0x08`, status bits 0 and 1 |
| Volume Up | PM8150 GPIO 6, peripheral `0xc5`, bit 0, low = pressed |

What differs from sky:
- ABL's values and `androidboot.sky_loader` go on the kernel command line, not in a bootconfig.
- It starts the test ROM only if ABL asked for Android (`androidboot.force_normal_boot=1`). Recovery and fastbootd use the
  same kernel, and a test ROM started that way could offer to wipe the real data.
- If Volume Up cannot be read it boots the main ROM, because there would be no way to cancel.
- `androidboot.init_fatal_reboot_target` is dropped, and the tree's own fstab (`/firmware/android/fstab`) is disabled.
- The reason for a fallback is shown, but not saved for the main ROM: there is no bootconfig to put it in.

skytool picks the loader by the boot header (v3 = pipa, v4 = sky; skytool/src/device.rs), and flash_loader.sh refuses one that is not for the phone.

### To check on a tablet, before any test boot

1. `cat /proc/cmdline` (remove serial numbers): force_normal_boot, dtb_idx, dtbo_idx and slot_suffix are there.
2. The cust partition: exists, ext4, on LUN 0, with room for about 100 MB.
3. Weaver: `ls /data/system_de/0/spblob/ | grep weaver` (root). Any file: read "Weaver" above before a test boot.
4. Loader alone, main ROM only: picture, all three buttons, "CUST OK". Have the stock boot.img ready in fastboot.
