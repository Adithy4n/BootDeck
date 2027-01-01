/* SPDX-License-Identifier: GPL-2.0 */
/*
 * Add to a prepared ROM tree what ABL added to the running tree. The list comes
 * from comparing a real sky tree (main ROM, kernel 5.10) with its stock DTB 8 +
 * overlay 27. Uses libfdt. A 6.6.166 ROM was started with it too.
 */
#include "merge.h"
#include "device.h"

/* Copy one property; nothing to do if ABL's tree does not have it. */
static int copy_prop(void *to, const void *abl, const char *path, const char *name)
{
	int from = fdt_path_offset(abl, path), node, len;

	if (from < 0)
		return 0;
	const void *val = fdt_getprop(abl, from, name, &len);
	if (!val)
		return 0;
	node = fdt_path_offset(to, path);
	if (node < 0)
		return 0;	/* a driver node this ROM does not have */
	return fdt_setprop(to, node, name, val, len);
}

/* Copy a node with its properties and children under parent. */
static int copy_node(void *to, int parent, const void *abl, int from, int depth)
{
	const char *name = fdt_get_name(abl, from, 0);
	int node, off, len, err;

	if (!name || depth > 8)
		return -FDT_ERR_BADSTRUCTURE;
	node = fdt_subnode_offset(to, parent, name);
	if (node == -FDT_ERR_NOTFOUND)
		node = fdt_add_subnode(to, parent, name);
	if (node < 0)
		return node;
	fdt_for_each_property_offset(off, abl, from) {
		const char *pname;
		const void *val = fdt_getprop_by_offset(abl, off, &pname, &len);
		if (!val)
			return -FDT_ERR_BADSTRUCTURE;
		/* a copied phandle could collide with one of the ROM's */
		if (!strcmp(pname, "phandle"))
			continue;
		err = fdt_setprop(to, node, pname, val, len);
		if (err)
			return err;
	}
	fdt_for_each_subnode(off, abl, from) {
		err = copy_node(to, node, abl, off, depth + 1);
		if (err)
			return err;
	}
	return 0;
}

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))

/* Strings are kept inside the structs: the loader must have no address tables. */
struct fixed { char path[80], name[40]; };

static int copy_fixed(void *to, const void *abl, const struct fixed *f, unsigned int n)
{
	for (unsigned int i = 0; i < n; i++) {
		int err = copy_prop(to, abl, f[i].path, f[i].name);
		if (err)
			return err;
	}
	return 0;
}

#define MDP "/soc/qcom,mdss_mdp@ae00000"
#define VCM MDP "/qcom,sde-sspp-vig-blocks/vcm@0"

#ifdef NO_DT_FSTAB
/* Init must use the ramdisk fstab: the tree's own one names real partitions. ABL does this too. */
static int no_dt_fstab(void *tree)
{
	int node, top = fdt_path_offset(tree, "/firmware/android/fstab");

	if (top < 0)
		return 0;
	fdt_for_each_subnode(node, tree, top) {
		int err = fdt_setprop(tree, node, "status", "disabled", 9);
		if (err)
			return err;
	}
	return 0;
}
#else
#define no_dt_fstab(tree) 0
#endif

#ifdef DROP_WORD
static int unwanted(const char *w, int n)
{
	static const char key[] = DROP_WORD;
	int k = sizeof(key) - 1;

	return n >= k && !memcmp(w, key, k);
}
#else
#define unwanted(w, n) 0
#endif

int sky_fixup(void *tree, const void *abl)
{
	/* what ABL set in the running tree, read from ABL's tree */
	static const struct fixed boot[] = {
		{ "/", "model" }, { "/", "compatible" },
		{ "/", "qcom,msm-id" }, { "/", "qcom,board-id" },
		{ "/chosen", "bootargs" }, { "/chosen", "kaslr-seed" },
		{ "/chosen", "rng-seed" },
		{ "/chosen", "linux,initrd-start" }, { "/chosen", "linux,initrd-end" },
		{ "/aliases", "serial0" }, { "/aliases", "serial1" },
	};
#ifdef COPY_ABL_HW
	/* driver settings, taken from a 5.10 tree. Not checked for 6.6. */
	static const struct fixed hw[] = {
		{ "/firmware/qcom_scm", "compatible" }, { "/firmware/qcom_scm", "interrupts" },
		{ "/firmware/qcom_scm", "qcom,max-queues" },
		{ "/soc/qcom,wdt@17410000", "status" }, { "/soc/timer", "always-on" },
		{ MDP, "qcom,sde-qseed-scalar-version" },
		{ MDP, "qcom,sde-qseed-sw-lib-rev" },
		{ MDP, "qcom,sde-sspp-qseed-off" },
		{ VCM, "qcom,sde-vig-qseed-off" },
		{ VCM, "qcom,sde-vig-qseed-size" },
	};
#endif
	/* nodes taken whole; /memory must be there */
	static const char nodes[][16] = { "memory", "ddr-regions", "hypervisor", "project-info" };
	int err;

	if (fdt_check_header(tree) || fdt_check_header(abl) ||
	    !fdt_getprop(tree, 0, "sky,prepared", 0))
		return -FDT_ERR_BADMAGIC;
	if (fdt_path_offset(abl, "/memory") < 0 || fdt_path_offset(tree, "/chosen") < 0)
		return -FDT_ERR_NOTFOUND;
	for (unsigned int i = 0; i < COUNT(nodes); i++) {
		int from = fdt_subnode_offset(abl, 0, nodes[i]);
		if (from < 0)
			continue;
		err = copy_node(tree, 0, abl, from, 0);
		if (err)
			return err;
	}
	err = copy_fixed(tree, abl, boot, COUNT(boot));
#ifdef COPY_ABL_HW
	if (!err)
		err = copy_fixed(tree, abl, hw, COUNT(hw));
#endif
	return err ? err : no_dt_fstab(tree);
}

/* Is the word w[0..n) one of the words of line, or of an "a " line of a drop list? */
static int in_line(const char *line, int len, const char *w, int n)
{
	for (int i = 0; i + n <= len; i++)
		if ((!i || line[i - 1] == ' ') && (i + n == len || line[i + n] == ' ') &&
		    !memcmp(line + i, w, n))
			return 1;
	return 0;
}

static int dropped(const char *drop, int len, const char *w, int n)
{
	for (int i = 0; i < len;) {
		int e = i;
		while (e < len && drop[e] != '\n')
			e++;
		if (e - i == n + 2 && drop[i] == 'a' && drop[i + 1] == ' ' && !memcmp(drop + i + 2, w, n))
			return 1;
		i = e + 1;
	}
	return 0;
}

/* Append the words of src that out lacks, leaving out the listed ones. New length, or -1. */
static int add_words(char *out, int len, int cap, const char *src, int max,
		     const char *drop, int drop_len)
{
	for (int i = 0; i < max && src[i];) {
		int n = 0, quoted = 0;
		for (; i + n < max && src[i + n] && (quoted || src[i + n] != ' '); n++)
			quoted ^= src[i + n] == '"';
		if (n && !unwanted(src + i, n) && !dropped(drop, drop_len, src + i, n) && !in_line(out, len, src + i, n)) {
			if (len + n + 2 > cap)
				return -1;
			if (len)
				out[len++] = ' ';
			memcpy(out + len, src + i, n);
			len += n;
		}
		i += n ? n : 1;
	}
	return len;
}

/*
 * The test ROM's bootargs: what the firmware added (ABL's line, less any
 * listed words; it is empty now), then the ROM's own tree, vendor_boot words.
 */
int sky_args(void *tree, const void *abl, const char *drop, int drop_len,
	     const char *boot_cmd, int boot_max, const char *vendor_cmd, int vendor_max,
	     char *out, int cap)
{
	int a = fdt_path_offset(abl, "/chosen"), t = fdt_path_offset(tree, "/chosen");
	int alen = 0, tlen = 0, len = 0;

	if (a < 0 || t < 0)
		return -1;
	const char *args = fdt_getprop(abl, a, "bootargs", &alen);
	const char *own = fdt_getprop(tree, t, "bootargs", &tlen);
	if (!args || alen < 1)
		return -1;
	len = add_words(out, len, cap, args, alen, drop, drop_len);
	if (len >= 0 && own && tlen > 0)
		len = add_words(out, len, cap, own, tlen, 0, 0);
	if (len >= 0)
		len = add_words(out, len, cap, boot_cmd, boot_max, 0, 0);
	if (len >= 0)
		len = add_words(out, len, cap, vendor_cmd, vendor_max, 0, 0);
	if (len < 0)
		return -1;
	out[len++] = 0;
	return fdt_setprop(tree, t, "bootargs", out, len) ? -1 : 0;
}

/* Length of ABL's own words as sky_args writes them, rebuilt in out. -1 if too long. */
int sky_abl_len(const void *abl, char *out, int cap)
{
	int a = fdt_path_offset(abl, "/chosen"), alen = 0;
	const char *args = a < 0 ? 0 : fdt_getprop(abl, a, "bootargs", &alen);

	return args && alen > 0 ? add_words(out, 0, cap, args, alen, 0, 0) : -1;
}

int sky_layout_ok(const void *tree, unsigned int n)
{
	if (n < 40 || fdt_magic(tree) != FDT_MAGIC || fdt_version(tree) < 17 ||
	    fdt_last_comp_version(tree) > 17)
		return -1;
	uint64_t total = fdt_totalsize(tree), rsv = fdt_off_mem_rsvmap(tree);
	uint64_t st = fdt_off_dt_struct(tree), stn = fdt_size_dt_struct(tree);
	uint64_t str = fdt_off_dt_strings(tree), strn = fdt_size_dt_strings(tree);

	if (total > n || rsv < 40 || (rsv & 7) || rsv > st || (st & 3) || (stn & 3) ||
	    st + stn > str || str + strn > total)
		return -1;
	/* a reserve map without its end would make libfdt reorder the blocks */
	int k = fdt_num_mem_rsv(tree);
	return k >= 0 && rsv + 16 * ((uint64_t)k + 1) <= st ? 0 : -1;
}

/* The next (address, size) pair of /reserved-memory with 2 + 2 cells. */
struct walk { int node; unsigned int at; };

/* Two cells. A property is only 4 byte aligned, so never read 8 at once. */
static uint64_t cells(const unsigned char *p)
{
	const fdt32_t *v = (const fdt32_t *)(const void *)p;

	return (uint64_t)fdt32_ld(v) << 32 | fdt32_ld(v + 1);
}

static int next_region(const void *t, struct walk *w, uint64_t *from, uint64_t *to,
		       int only_nomap)
{
	while (w->node >= 0) {
		int len;
		const unsigned char *reg = fdt_getprop(t, w->node, "reg", &len);

		if (reg && (int)w->at + 16 <= len &&
		    (!only_nomap || fdt_getprop(t, w->node, "no-map", 0))) {
			*from = cells(reg + w->at);
			*to = *from + cells(reg + w->at + 8);
			w->at += 16;
			return 1;
		}
		w->node = fdt_next_subnode(t, w->node);
		w->at = 0;
	}
	return 0;
}

static struct walk regions(const void *t)
{
	int top = fdt_path_offset(t, "/reserved-memory");
	struct walk w = { top < 0 ? -1 : fdt_first_subnode(t, top), 0 };

	return w;
}

int sky_reserved_covers(const void *tree, const void *abl, uint64_t *bad)
{
	struct walk a = regions(abl);
	uint64_t from, to, f, t;

	while (next_region(abl, &a, &from, &to, 1)) {
		while (from < to) {
			struct walk r = regions(tree);
			int got = 0;

			while (!got && next_region(tree, &r, &f, &t, 0))
				got = f <= from && from < t;
			if (!got) {
				*bad = from;
				return -1;
			}
			from = t;
		}
	}
	return 0;
}

int sky_reserved_hits(const void *tree, uint64_t from, uint64_t to)
{
	struct walk r = regions(tree);
	uint64_t f, t;

	while (next_region(tree, &r, &f, &t, 0))
		if (from < t && to > f)
			return 1;
	for (int i = 0; i < fdt_num_mem_rsv(tree); i++)
		if (!fdt_get_mem_rsv(tree, i, &f, &t) && from < f + t && to > f)
			return 1;
	return 0;
}
