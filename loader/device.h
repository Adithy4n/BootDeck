/*
 * The phone the loader is built for: devices/NAME/loader.h, found with -Idevices/NAME.
 * There is no default phone: without that folder it does not compile. A device header
 * holds addresses and switches only. The shared code tests the switches, never the phone's name:
 *   FB_BASE, FB_W, FB_H	the framebuffer and the panel's size in pixels, held upright
 *   UI_NUM, UI_DEN	how much larger the menu is drawn: UI_NUM / UI_DEN. The layout is the
 *			panel divided by that, and must be at least 1080 x 2314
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
/* The layout's size. Everything on the screen is placed from these, so it fills any panel. */
#define UI_W		(FB_W * UI_DEN / UI_NUM)
#define UI_H		(FB_H * UI_DEN / UI_NUM)
/* layout units to panel pixels */
#define PX(v)		((v) * UI_NUM / UI_DEN)
/* a panel pixel, not a layout unit */
#define PIXEL(x, y)	(FB_BASE + 4UL * ((y) * FB_W + (x)))
_Static_assert(PX(UI_W) == FB_W && PX(UI_H) == FB_H, "FB_W and FB_H must divide by UI_NUM / UI_DEN");
_Static_assert(UI_W >= 1080 && UI_H >= 2314, "the layout does not fit: lower UI_NUM / UI_DEN");
