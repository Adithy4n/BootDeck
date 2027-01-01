/* SPDX-License-Identifier: GPL-2.0 */
#include <libfdt.h>

/* PC/Termux (prepare.c): the ROM's DTB plus its overlay, marked "sky,prepared". */
int sky_prepare(void *out, int cap, const void *base, void *overlay);
/*
 * Loader (merge.c): copy the firmware's per-boot values (memory, seeds, initrd,
 * serial aliases) from ABL's tree into a prepared tree opened with room to grow.
 */
int sky_fixup(void *tree, const void *abl);
/* Set the tree's bootargs. drop holds "a <word>" lines: the main ROM's words. */
int sky_args(void *tree, const void *abl, const char *drop, int drop_len,
	     const char *boot_cmd, int boot_max, const char *vendor_cmd, int vendor_max,
	     char *out, int cap);
/* Length of ABL's words at the start of sky_args' line, rebuilt in out. */
int sky_abl_len(const void *abl, char *out, int cap);
/* 0 if the header's blocks lie in order inside n bytes; libfdt trusts them. */
int sky_layout_ok(const void *tree, unsigned int n);
/* 0 if tree reserves every no-map region of abl. -1 with the address in *bad. */
int sky_reserved_covers(const void *tree, const void *abl, uint64_t *bad);
/* 1 if tree reserves any byte of from..to. */
int sky_reserved_hits(const void *tree, uint64_t from, uint64_t to);
