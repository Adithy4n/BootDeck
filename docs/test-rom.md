# The 6.6 test ROM on sky: findings

Looked at on 2026-12-27. Current state: AGENTS.md. How the images are mounted: ramdisk/INIT.md.

- Kernel 6.6.166, raw ARM64. boot header: Android 17, patch 2026-12.
- 4 DTBs and 4 overlays (Sky, Sky 4GB; msm-id 0x238 and 0x25a).
- vendor_boot fstab: system/etc/fstab.qcom. No init_fatal_reboot_target in its bootconfig.
- vendor ext4 on the phone (erofs, about 320 MiB, in the uploaded files); odm, vendor_dlkm and system_dlkm erofs.

On the phone (2026-12-29) it got through first stage; the log stops at SELinux load, where logging ends. With the misc label
(`skytool vendor-fix` writes it now) the owner reported that the enforcing boot succeeded.

All images must come from one build: uploaded files and a payload of two builds differed in vendor size and patch level.
