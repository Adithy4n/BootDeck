<div align="center">

# BootDeck

**Run other AOSP-based ROMs next to your main one on your Xiaomi device, without repartitioning.**

Every ROM lives inside `/data` with its own separate data. A small loader asks which one to start.

</div>

| Device | Codename | Chip | State |
|---|---|---|---|
| Redmi 12 5G, POCO M6 Pro 5G | **sky** | SM4450 | Working |
| Xiaomi Pad 6 | **pipa** | SM8250 | Working |

## Features

- **Choose at startup** with the volume and power buttons, or boot a ROM just once from the app
- **Dualboot and multiboot**: one extra ROM by default, or several, each with its own name, system and data. Turn multiboot on in
  **Advanced > Several ROMs**
- **Flash from the app**: full OTA zips and kernel zips
- **Magisk** for a ROM, without touching the main one
- **No repartitioning**: the loader never writes to storage, and any error starts the main ROM

## How it works

```
power on --> loader --+-- Volume Up, or any error --> main ROM
                      |
                      '-- your choice --> the ROM's own kernel --> its system and data, from images in /data
```

| Where on the device | Holds |
|---|---|
| active boot slot | stock kernel + loader |
| `cust` | the menu, and each ROM's boot files |
| `/data/gsi/test/NAME` | each ROM's system and data |

## Before flashing

- **Back up your data**, and keep the copy off the device.
- Keep the stock boot, vendor_boot, dtbo and vbmeta on a PC, and check that fastboot sees the device.
- Patch only the original boot.img. Reboot only after the app reports success.
- **Formatting the main ROM also removes your other ROMs.** They live inside its storage, so a factory reset or a data format deletes them
  and everything in them. Back up what you need from every ROM first. The loader stays, and you can flash your ROMs again afterwards.
- Never flash the firmware from a ROM zip.
- If the device does not boot: `fastboot flash boot_a boot.img` (your active slot).
- If a write fails, read the log before trying again. If recovery ever offers a factory reset, choose **Try again**.

## Use

The app needs root.

1. **Boot loader > Install loader**
2. **Flash ROM**, and pick the ROM's full OTA zip.
3. Restart, and pick the ROM in the menu: **Volume Down** = next, **Power** = select, **Volume Up** = main ROM.

| In the app | Does |
|---|---|
| Choose ROM | picks, adds or renames a ROM. The other buttons work on it |
| Boot once | restarts straight into the ROM, for that start only. Hold Volume Up to get the main ROM instead |
| Flash kernel | writes a kernel zip to the ROM |
| Format ROM data | clears the ROM's apps and files, and keeps the ROM |
| Erase ROM | removes the ROM and its data |
| Menu > Boot menu | the name the startup menu shows, how long it waits (0 to 20 s), and which ROM starts by itself |
| Menu > Logs | saves or shares logs, with serial numbers, IMEI, MAC and mail addresses masked |
| Menu > Advanced | boot logging, Magisk Manager, change init, several ROMs, data size, remove the loader |

More: [app/README.md](app/README.md)

**BootDeck Kernel** is a second, small app for inside a rooted dualbooted ROM: it flashes an AnyKernel3 zip to that ROM only.

## Status

Verified: AOSP-based ROMs on both devices.

## Build

On GitHub: **Actions > Build all > Run workflow**.

| Option | Does |
|---|---|
| `device` | all, sky or pipa. With one device, the app refuses any other |
| `apk` | builds both apps: BootDeck, with Magisk inside, and BootDeck Kernel |
| `loader` | userdebug: the ROM menu, then only the logo. eng: every log line on the screen, for finding problems |
| `release` | a release APK. Not ticked = a debug APK. With `apk` and `sign` also ticked, both APKs go into a GitHub pre-release named after `versionName`: raise it each time |
| `sign` | signs the APK with your key (`KEYSTORE_*` and `KEY_*` secrets) |
| `ssh` | builds nothing: opens a runner you can log in to |

## Documentation

| Read this | For |
|---|---|
| [Porting](docs/PORTING.md) | another device, checks and boot logs, and the facts about sky and pipa |
| [Loading](docs/loading.md) | how the loader starts a ROM |
| [Kernel zips](docs/kernel-zip.md) | making and flashing them |

## Credits

BootDeck stands on the work of these people and projects. Thank you.

| Project | By | For | Licence |
|---|---|---|---|
| [Android Open Source Project](https://source.android.com) | Google and contributors | init, libfiemap, liblp and the image tools | Apache-2.0 and others |
| [Magisk](https://github.com/topjohnwu/Magisk) | topjohnwu | root for the ROMs, as a modified build | GPL-3.0 |
| [otaripper](https://github.com/syedinsaf/otaripper), with the AERA additions | syedinsaf, AERA | reading OTA zips | [Apache-2.0](ripper/source/LICENSE) |
| [pipa_utils](https://github.com/domin746826/pipa_utils), with teto_bootloader | domin746826 | the boot menu idea, UFS reading, and pipa's hardware | [GPL-3.0](third_party/LICENSE.pipa_utils) |
| [AnyKernel3](https://github.com/osm0sis/AnyKernel3) | osm0sis | the kernel zip layout and its command names | its own |
| [DualBootKernelPatcher](https://github.com/Project-Aloha/DualBootKernelPatcher) | Project Aloha, after WOA-Project | the idea of a loader inside the kernel that hands back to the stock one | MIT |
| [Roboto](https://github.com/googlefonts/roboto) | Google | the font of the startup menu | Apache-2.0 |
| [sky-linux](https://github.com/orange200213/sky-linux) | its authors | the font of the loader's log, and the reference for sky's boot shim | [GPL-2.0](third_party/LICENSE.sky-linux) |
| libfdt | David Gibson and contributors | device trees | [GPL-2.0-or-later or BSD-2-Clause](third_party/libfdt) |
| [erofs-utils](https://github.com/erofs/erofs-utils), [lz4](https://github.com/lz4/lz4) | their authors | filesystem tools | [licences](tools/erofs-arm64/LICENSES) |
| [BoringSSL](https://github.com/google/boringssl) | Google | crypto in the init | its own |

Someone missing? Open an issue and they will be added.

## Licence

BootDeck is free software under the **[GNU GPL v3.0](LICENSE)**. You may use, study, share and change it. If you share a changed
version, share its source under the same licence.

Parts from other projects keep the licences listed above, and a file with its own SPDX header keeps that one. It comes with no
warranty: you flash at your own risk.

*Not made or supported by Xiaomi, Google or the Magisk project.*
