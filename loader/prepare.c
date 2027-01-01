/* SPDX-License-Identifier: GPL-2.0 */
/* The slow half of the merge, done once before boot. Not linked into the loader. */
#include "merge.h"

int sky_prepare(void *out, int cap, const void *base, void *overlay)
{
	int err = fdt_open_into(base, out, cap);

	/* ABL takes the root IDs from the overlay: do the same with the ROM's own */
	static const char *const ids[] = { "model", "compatible", "qcom,msm-id", "qcom,board-id" };
	for (unsigned int i = 0; !err && i < sizeof ids / sizeof *ids; i++) {
		int len;
		const void *val = fdt_getprop(overlay, 0, ids[i], &len);
		if (val)
			err = fdt_setprop(out, 0, ids[i], val, len);
	}
	if (!err)
		err = fdt_overlay_apply(out, overlay);
	if (!err)
		err = fdt_setprop(out, 0, "sky,prepared", "", 0);
	return err ? err : fdt_pack(out);
}
