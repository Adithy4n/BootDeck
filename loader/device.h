/*
 * The phone the loader is built for: devices/NAME/loader.h, found with -Idevices/NAME.
 * There is no default phone: without that folder it does not compile. A device header
 * holds addresses and switches only. The shared code tests the switches, never the phone's name:
 *   PANEL_PIXELS	the panel is larger than the layout: clear all of it
 *   UFS_NO_SMMU	storage addresses are physical, the SMMU is left alone
 *   VOL_UP_PPID	Volume Up is behind the PMIC (else VOL_UP_IN is a register)
 *   CMDLINE_ONLY	boot header v3: no bootconfig, values go on the command line
 *   KERNEL_419		the kernel may have a text offset and no EFI header
 *   NO_DT_FSTAB	disable the fstab in the device tree
 *   DROP_WORD		a command line word that must not reach the test ROM
 *   COPY_ABL_HW	copy ABL's driver settings into the test ROM's tree
 *   DEVICE_MARK	text that tells this loader from sky's
 */
#include "loader.h"
/* x stays without brackets: sky's build must not change by a byte */
#define PIXEL(x, y)	(FB_BASE + 4UL * ((y) * FB_W + x))
