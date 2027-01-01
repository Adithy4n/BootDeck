#pragma once
#define CFG_MAX 8
#define CFG_STR 96
/* image_set: the ROM's title in the menu, _ for a space. name: what the patched init gets */
struct entry { char name[CFG_STR], boot[CFG_STR], vendor_boot[CFG_STR], dtbo[CFG_STR], image_set[CFG_STR]; int files;
    /* a files entry boots only with its own tree (skytool prepare-dtb) and the list
       of the main ROM's cmdline words and bootconfig keys to leave out */
    char dtb[CFG_STR], drop[CFG_STR];
    /* expected sums of kernel, vendor ramdisk, ramdisk (skytool sums); bit n of has: sum[n] given */
    unsigned sum[3]; int has; unsigned sum_dtb; int has_sum_dtb; unsigned sum_drop; int has_sum_drop; };
struct cfg { struct entry e[CFG_MAX]; int n, def, timeout, direct; };
/* Returns 0 on success, -1 if the caller must boot the main ROM. */
int cfg_parse(const char *s, unsigned long len, struct cfg *c);
