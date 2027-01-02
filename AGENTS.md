# AGENTS.md: the one file for every AI

The app is called BootDeck. Its ID stays com.sky.sandbox (updates and the scripts need it).
Rules, current state, open work and decisions. For people: README.md. Another phone: docs/PORTING.md.
There is no history file: what matters later goes into "Lessons" below, the rest is in git.

## Goal
On Xiaomi sky (SM4450) and pipa (SM8250), boot one or more other AOSP ROMs chosen from a config file, without repartitioning
and without affecting the main ROM's /data. The loader is mandatory. Done = the test kernel, vendor_boot, dtbo and super
images run, and a reboot returns to an intact main ROM.

## State (2027-01-01)
Mark what was seen on the phone, what was only checked on a PC, and what is a guess.

**DO NOT BOOT `rom` on a phone with data you care about.** After a test boot on 2026-12-29 the main ROM rejected the correct
password and the owner had to wipe data. Cause not proven, fix not proven on a phone:
- The test boot ran fully, with gatekeeperd on the shared gatekeeper hardware. The real /data and /metadata were not mounted.
- Likely cause: AOSP gatekeeperd calls deleteAllUsers() on the first boot of a fresh /data unless ro.gsid.image_running is true.
- Fix: `skytool patch-ramdisk` sets `ro.gsid.image_running=1` in the boot ramdisk (Flash ROM, Change init and kernel flash all
  use it). It also offsets gatekeeper user IDs by 1000000. Never remove this guard. Side effects not checked.
- Other possible cause: Weaver. Owner: not needed for sky. Not recorded from the phone (docs/PORTING.md).

Seen on the phone:
- Loader v0.2 starts a 6.6.166 ROM on slot _b (owner's log, 2027-01-01): kernel to SELinux load 1.76 s, about 1 s of it the debug init's pauses.
- imgtool write and verify, the buttons, stock copies booting from cust with their own tree (B18). v0.2 is the last loader reported.
- 5.10 test ROM: booted fully once (then the lockout above). First stage works: device nodes, test super mapped, root switched.
- 6.6.166 test ROM on slot _b: first stage works (patch-init renames *_a to the active slot). Owner then reported an enforcing
  boot "Succeeded": no log, and whether the main ROM still took its password afterwards was not reported.
- The boot HAL needs /dev/block/mapper/misc labelled misc_block_device in the test vendor, or vold waits for it forever and /data
  is never mounted. `skytool vendor-fix` (Flash ROM) writes the label.
- odm is erofs on that ROM: its SELinux policy cannot be edited. Boot logging lays a copy over it instead (below).
- Loop devices give I/O errors on the phone: use device-mapper (`skytool dm`).
- crDroid 17 v13.2 reports HyperOS's fingerprint in the OTA metadata, so pick-init reads ro.bootimage.build.id from boot.img first.
- AOSPA 17 (sky): fixed, says the owner (2027-01-02). It has a double build ID (CQ2A...-CP2A...: pick-init takes the part it knows) and
  no build.prop in the boot ramdisk (patch-ramdisk makes it, with its folders: the kernel silently drops a file without them).
- The debug log ends when SELinux starts enforcing: the end of the log is not where the boot stops.

Owner (2027-01-01): working on both sky and pipa. Which loader and ROM builds, and what was checked, was not said. No phone result is recorded for:
loader v0.14, several ROMs, Boot once, Remove loader, Change init by button, the Magisk installer, kernel zips.

Another user's phone (2027-01-01, slot _b, KOWSU in LKM mode): Install loader stopped with "would overwrite data after the boot contents" and wrote
nothing. Likely cause: a 16 KiB boot signature before the vbmeta, which fit-boot left there. Fixed and tested on a PC only; no dump of that boot.

## Lessons (bugs that were fixed: do not bring them back)
Protecting the main ROM
- `ro.gsid.image_running=1` in the test boot ramdisk (see State), and `ro.crypto.metadata_init_delete_all_keys.enabled=false` in the test
  vendor: otherwise the test ROM could delete the main ROM's keys. sky-rip refuses a ROM where another partition turns it on.
- liblp resolves the table's block device "super" by name to the REAL super: imgtool passes its own opener (TestSuperOpener).
- The test data image is called userdata_sky: vold makes a device-mapper device "userdata" itself, and the names would clash.
- pipa: recovery and fastbootd use the same kernel. Start a test ROM only with androidboot.force_normal_boot=1.

Init
- The SELinux stub in build-init.yml returns true with an empty context. With false, init makes no device nodes.
- The test super has only *_a partitions: patch-init renames them in memory to the active slot.
- Android 17 moved fs_mgr out of system/core: imgtool and lptools are built from Android 16, and check_lp_version.sh compares the format.
- Android 15 was tried and dropped. Its sources need NDK 27, whose headers lack three functions they use. No build of it passed.

Loader
- ABL leaves the UFS chip powered down (sense key 2): send START STOP UNIT to LUN 0xD0 first. Read the request list's address, never hardcode it.
- Trees in vendor_boot are packed without padding. A kernel may be larger than its header's image_size. Write our bootconfig line first:
  ABL's may hold a NUL.

Tools and scripts
- Check everything (images whole, partitions there, room on cust and /data) before the first delete. Compare after every copy; boot.cfg goes last.
- Size a copy of an erofs partition from its file sizes: du counts compressed blocks.
- fit-boot moves everything from the boot contents to the end of the vbmeta as one block (a 16 KiB boot signature can stand first) and raises the
  footer's original size: KernelSU refuses a boot with the loader otherwise ("invalid avb original image size").
- A backup of the slot must equal the slot. A half written image must be deleted, or a later run keeps it as good.
- Check the policy editor (skytool/src/sepolicy.rs) on a full-size policy after a change (its real_policy test): a small one missed the table
  that policy version 35 adds.
- merge_dt is built for each phone: one built for sky checked pipa's tree wrongly.
- Android's umount releases the loop device by itself: losetup -d afterwards fails.
- Magisk builds all ABIs at once and each rewrote the same generated file: with a warm sccache a compiler read it empty. sky-race.patch moves
  finished files into place. Clearing the cache only hides it.
- Known and left: a ROM that crashes within 90 s of "Boot once" may be started once more.

## Open work, in order
1. Owner backs up. Flash ROM or Change init, so that the test boot has the guard; `getprop ro.gsid.image_running` must print 1.
2. Loader v0.14 (turns the instruction cache on, never run on a phone): picture, logo coming back, all buttons, the main ROM, then the test ROM. Keep the stock boot.img in fastboot reach.
3. Test with a throwaway PIN: boot rom once, go to the main ROM, reboot again, enter the PIN. Main ROM and data intact?
4. Boot once: does it start the ROM, and is the restart after that the normal menu? If the menu shows at once, the clock was not in
   the window: run `cat /sys/class/rtc/rtc0/since_epoch` before and after a restart.
5. A second ROM: install, boot, erase it, and check that the first one still boots.
6. Magisk from the app, then undo it. Then a kernel-only zip, a dlkm ramdisk, and vendor_dlkm or system_dlkm.
7. Check what else touches persist (real, mounted by the test ROM) and whether the boot HAL writes slot flags to the real partition table.
8. 6.6: which values copied from ABL suit it (the list is from 5.10; 6.6 sources name qcom_scm "qcom,scm"), and whether to
   separate main ROM words again (main.drop; never drop `bootconfig`). docs/kernel66.md.
9. pipa: the checks at the end of docs/PORTING.md.
10. Recovery menu (owner: later).

Dropped by the owner (2027-01-01), do not start them: recovery wipe protection, a keystore patch, the Android 15 init.

## Fixed decisions
- No init_boot, no repartitioning, no format. Metadata encryption stays on.
- cust holds boot.cfg and each ROM's boot, vendor_boot, dtbo and tree. Super images and test userdata live in /data/gsi/test/NAME, made
  with AOSP libfiemap by our own installer and pinned. The DSU install flow is not used and DSU is never enabled.
- The loader never reads /data: metadata encryption means it would only see ciphertext.
- We write our own loader, entered by redirecting the kernel header branch. It then resumes the stock kernel.
- Volume Up forces the main ROM. Any loader error boots the main ROM. After a ROM is picked there is no cancel step (v0.3).
- A button press counts only as a tap: pressed and released within 1 second. Ignore anything held longer, and any button already
  down when the loader starts checking. Exception: Volume Up held at the start of a one-time boot gives the main ROM.
- No test ROM source changes: only copies of its boot, vendor_boot and vendor images are patched.
- Never hardcode the Android version: `skytool rom-info` and `pick-init` read it. Refuse if there is no init for it.
- system_dlkm: include it if the test ROM has it or its fstab lists it.
- Test vendor_boot: androidboot.init_fatal_reboot_target is removed, so init falls back to the bootloader. Never copy it from ABL.
- AOSP-based test ROMs only. No limit on the security patch level (owner, 2027-01-01: the data is separate). No HyperOS-only support (e.g. mi_ext).
- Root is available; add SELinux rules as needed.
- vbmeta and vbmeta_system: kept, never flashed or verified. Drop avb= and avb_keys from the test fstab (vendor_boot and vendor), or init
  checks the test partitions against the main ROM's vbmeta. So test images are not verified: use only ROMs from a source you trust.
- sky needs the dlkm ramdisk from vendor_boot. Any tool that repacks vendor_boot keeps that fragment and the ramdisk table.
- Trees: the ROM's own DTB and DTBO, plus ABL's IDs, hardware values, cmdline and bootconfig. main.drop is checked, not applied.
- The boot header's OS version stays as it is.
- The test system is a single-slot virtual device: slot _a only, no COW, snapshots or merge. Keep OTA off in the ROM.
- imgtool write never overwrites: delete the old super, write the new one, verify. If it fails, the ROM must not boot; write it again.
- Replace super, boot, vendor_boot and dtbo from the SAME ROM build, and only from the main ROM.
- Keep test userdata and metadata by default. Wiping them needs a clear confirmation.

### Boot logging (Advanced > Boot logging, `skytool boot-log`)
- The app has two inits for each Android version: normal (init-patched-TAG) and logging (init-logging-TAG, with ramdisk/sky_log.h). The tick
  swaps them on cust. The normal one has no logging code.
- The policy: a copy of the ROM's precompiled one in which only the domain "kernel" (the logger's) is permissive, in /vendor/etc/sky_log_policy.
  Our init bind-mounts it over odm's or vendor's file before the ROM loads it. The ROM's own files are only read. Works on user builds.
- skytool edits the policy itself (src/sepolicy.rs); nothing of Magisk is used or needed. The app turns logging on again after Flash ROM.
- Making a whole ROM permissive is abandoned (abandoned/permissive). Root with Magisk is a separate thing, only in Advanced. Never run on a phone yet.

### Boot choice
- boot.cfg: `menu ask` (menu, then the default after `timeout` s; 0 = wait) or `menu direct` (the default after a 3 s window).
- ask: Volume Down = next entry, Power = boot it, Volume Up = main ROM. direct: Volume Up = main ROM.
- One-time boot: no menu, no countdown. The note in /multiboot/once holds PMIC clock times and dies by itself, as the loader never writes.
- The app sets the time and the default (tools/menu.sh, `skytool cfg menu`); Flash ROM keeps them.
- The app and the loader have one version: versionName in app/build.gradle.kts and BUILD in loader/stub.c (tests/test_wiring.sh). v0.14 is newer
  than v0.2 and v0.3: compare builds by what they can do, not by number.
- Two loaders, chosen with `loader` in Build all: userdebug (the ROM menu, then only the phone's logo; the log only after an error) and eng (every
  log line on the screen, the command line too, and 3 s to read it before the jump).
- Loaders are not in the repo: loader/build_stub.sh makes devices/*/stub.bin, CI builds them into skytool. Needed before cargo.
- Several ROMs: SKY_ROM=NAME, tools/rom.sh, skytool/src/rom.rs. An operation on one ROM never touches another.
- Entries may give sum_kernel, sum_vramdisk, sum_ramdisk (`skytool sums`). A mismatch boots the main ROM.

## Rules
- Never run fastboot flash/erase/format, dd to a block device, or gsi_tool enable/wipe. Print the command; the owner runs it.
- Never write to xbl, abl, tz, modem, super or userdata partitions. Loader storage code is read-only: no write commands at all.
- The test ROM must never mount the real userdata, metadata or super, or fall back to them.
- Edit copies of images, never the stock backups.
- Never boot a test ROM without the patched init. The loader does not check this: use Flash ROM, or run `skytool check` on the
  patched boot.img before copying it to cust. Stock copies of the main ROM are exempt.
- Never copy addresses from one chip to another. If a value is unknown, ask; do not guess.
- Kernel zips: only anykernel.sh, read and never run (docs/kernel-zip.md). Our own flash.sh format is gone (owner).
- kernelapp/ is the small app for inside the ROM. `skytool kernel-inside` writes dlkm partitions only if device-mapper shows they lie in the image
  "super": the real super is a disk partition and never that. Keep that check.
- No Python. Tools go in skytool (Rust), phone glue in sh. Do not bring back anything from abandoned/.
- Don't edit third_party/. Keep licence headers; credit pipa_utils and sky-linux.
- After changing a shared script run `sh app/sync.sh`.
- Run `sh tests/run.sh` after every change. Before giving the owner anything for the phone, test it with fake images: good input,
  missing files, truncated and corrupt data. Report untested work as untested; PC tests do not prove it works on the device.
- When reviewing a build, read the stubs in .github/workflows too, not only `skytool patch-init`.
- At the start of loader or init work, remind the owner to give the Android device tree for sky. Reference only.
- Strip serial number, cpuid, IMEI, MAC and similar from docs, logs, zips and replies (`skytool clean-log FILE`). Commands that ask for output must filter them.
- Commit only when the owner asks. Never rewrite git history.
- After a phone result update "State"; after a bug that could come back add one line to "Lessons". Say what was seen on a phone.
- When handing the owner a zip: the FULL repo, hidden folders (.github/workflows) included.

## Models (owner's rule, very important)
- Send simple tasks to a smaller model with the Agent tool. Pick the model per task, without asking.
- haiku: searches, file lists, log reading, doc wording, renames, syncing copies, running tests and reporting the result.
- sonnet: ordinary code changes with a clear description, and the bug check after the writing is done.
- Main model: loader, init patch, anything that writes to a phone, disk layout, and the final review of every diff.
- Give a subagent the files, the rules that matter and what to report. Check its work before logging it as done.

## Order of work
1. Write the change, and its line in "Lessons" if it needs one.
2. When everything is written: one bug check with a smaller model. The main model confirms each finding.
3. Squash at the end.

The phone has no compilers. Build and test on a GitHub runner: "Build all" with `ssh` ticked.

## If a test boot fails
| Failure | Ends at | Way back |
|---|---|---|
| init crash | fastboot | `fastboot reboot` or force off |
| kernel panic, early hang | loop or frozen | force off, Volume Up in the menu |
| framework crash loop | maybe a recovery prompt | Try again (never a factory reset: it erases REAL data), then Volume Up |

Last resort: `fastboot flash boot_a boot.img` with the saved unpatched image (the active slot). dd cannot fix a phone that does not boot.
Boot logs: docs/PORTING.md, "Flash and check".
