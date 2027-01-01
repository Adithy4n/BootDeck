UNOFFICIAL Magisk 31.1 installer for the TEST ROM of a sky loader dual boot, on sky (SM4450) or pipa (Xiaomi Pad 6).
EXPERIMENTAL. CI builds it, and the installer is tested with fake boot images. No run on a phone is recorded.
Not made or supported by the Magisk project. Do not report problems to them.

DANGER
- Booting a test ROM has locked a main ROM out before, and the data had to be wiped. The fix for
  that is also unproven on a phone. Back up everything off the phone first.
- The guard stops accidents only. Root can still write any partition.
- Never factory reset, "wipe data" or run an OTA in the test ROM.

NEEDS
sky or pipa, the loader set up with a test ROM on cust (patched sky init, /roms/test1/boot.img), and a
recovery on the main side. Nothing else is supported. Never flash this through the test entry.

INSTALL
1. Flash this zip in recovery.
2. Boot rom. CANCEL any "additional setup" prompt. Install sky-magisk-app.apk from this release (NOT the official app).
3. Check both show /dev/null:
   su -c 'ls -l /dev/block/by-name/boot_a /dev/block/by-name/userdata'
   If not, do not touch Direct Install, Restore Images or Uninstall in the app.

UNINSTALL
Add "uninstall" to the zip's file name and flash it. Do this before Change init or a kernel zip.

SOURCE AND LICENCE
GPLv3, see LICENSE. Built from https://github.com/topjohnwu/Magisk (the tag in the title) plus sky-app.patch, sky-contain.patch, sky-offline.patch and sky-race.patch.
The installer is META-INF/com/google/android/update-binary (a shell script, this is its source).

CONTAINMENT (not a sandbox)
Magisk never picks a pre-init partition, its scripts never write an image to a device, and the
reboot menu has no recovery, download or EDL entry. The app has no network permission.
Root in the test ROM can still write any partition, and modules can do anything root can.
The guard starts only when boot completes, and does not cover raw /dev/block/sdXN nodes.
Module sepolicy.rule files are NOT applied early, because there is no pre-init partition.

APP CHANGES
Module flashing and image patching ask for a safety PIN: 676769 (public, stops accidents only).
Direct Install, inactive slot install, Restore Images and Uninstall are disabled.
Do not update to the official app; it has none of this.
