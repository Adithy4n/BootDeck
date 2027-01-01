# A 6.6 test ROM
The main ROM is 5.10. ABL is the phone's firmware and stays the same for both.

## Needed from the ROM build
boot.img, vendor_boot.img, dtbo.img (into cust), and the matching super images (Flash ROM writes them).
The loader takes a raw ARM64 kernel in a v4 boot.img. A compressed kernel is refused.

## Sky entries in the sources (android_kernel_xiaomi_sm4450-devicetrees, lineage-24.0)
| File | msm-id | board-id |
|---|---|---|
| ravelin-sky-base.dts | 568, 602 (rev 0x10000) | 0, 0 |
| ravelin-sky-4gb-base.dts | 568, 602 | 0, 0x600 |
| ravelin-sky-overlay.dtso | 568, 602 | 0x1000B, 0 |
| ravelin-sky-4gb-overlay.dtso | 568, 602 | 0x1000B, 0x600 |

Take the 4gb pair only for a 4 GB phone. List a build's indexes with
`skytool prepare-dtb vendor_boot.img dtbo.img --list`.

## The tree (the values copied from ABL come from 5.10: review, AGENTS.md)
Flash ROM / sky_flash.sh build it from the ROM's own vendor_boot and dtbo. What the loader takes from ABL is listed in loading.md; the list is from 5.10.
It refuses a tree that does not reserve every no-map region ABL's tree has.

## What 6.6 needs beyond the loader
A 6.6.166 ROM was started on sky (docs/test-rom.md). Not everything in it was checked.
- From the ROM: boot, vendor_boot, dtbo and super images of the SAME build (5.10 modules do not load
  on 6.6), with an uncompressed kernel.
- The patched init built for the ROM's Android version.
- May need more work:
  - a missing firmware memory region (the screen shows the address; the main ROM boots);
  - an early hang: check whether the ROM's own watchdog, timer and qcom_scm nodes suit the firmware;
  - the phone's firmware comes from the 5.10 ROM; whether a 6.6 kernel works fully with it is unknown.

The ROM that was tried: docs/test-rom.md.
