/* Removed from the loader in B21. Reference only; not built. SPDX-License-Identifier: GPL-2.0 */

/* from loader/merge.c: ABL/main ROM values once copied into the ROM tree */
#define MDP "/soc/qcom,mdss_mdp@ae00000"
#define VCM MDP "/qcom,sde-sspp-vig-blocks/vcm@0"

int sky_fixup(void *tree, const void *abl, int same_kernel)
{
	/* values of this boot: wanted by every kernel */
	static const struct fixed boot[] = {
		{ "/", "model" }, { "/", "compatible" },
		{ "/", "qcom,msm-id" }, { "/", "qcom,board-id" },
		{ "/chosen", "bootargs" }, { "/chosen", "kaslr-seed" },
		{ "/chosen", "rng-seed" },
		{ "/chosen", "linux,initrd-start" }, { "/chosen", "linux,initrd-end" },
		{ "/aliases", "serial0" }, { "/aliases", "serial1" },
	};
	/* driver settings: only trusted for the main ROM's kernel */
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
	if (!err && same_kernel)
		err = copy_fixed(tree, abl, hw, COUNT(hw));
	return err;
}


/* from loader/stub.c: booting with ABL's tree (main ROM's DTB and overlay) */
/*
 * The entries ABL reports in its bootconfig, or the only one of a trimmed image.
 * Returns 0 if both loaded.
 */
static int load_dt(struct ctx *c, const struct boot_info *bi, const struct plan *p)
{
	struct node o;
	struct ln l;
	uint64_t base = p->dt, over = p->dt + DT_MAX, scratch = p->dt + 2 * DT_MAX;
	uint32_t hsize, dsize, len, count, esize, table, off;

	if (file_be(c, &c->fs, &p->vboot, 0, &len) ||	/* "VNDR" */
	    file_word(c, &c->fs, &p->vboot, 2096, &hsize) ||
	    file_word(c, &c->fs, &p->vboot, 2100, &dsize))
		return -1;
	off = (uint32_t)(UP(hsize, BLOCK) + UP(p->vsize, BLOCK));
	uint32_t total = count_dtbs(c, &c->fs, &p->vboot, off, dsize);
	uint32_t pick = total == 1 ? 0 : bi->dtb_idx;
	if (pick >= total)
		return -1;
	for (uint32_t i = 0; i < pick; i++) {
		if (file_be(c, &c->fs, &p->vboot, off + 4, &len))
			return -1;
		off += len;
	}
	if (file_be(c, &c->fs, &p->vboot, off + 4, &len) ||
	    load_tree(c, &p->vboot, off, len, base, scratch))
		return -1;
	start(&l, "CUST DTB  ");
	d_(&l, len);
	x_(&l, " SUM ", sum_mem(base, len));
	out(c, &l);
	uint32_t blen = len;

	if (fs_find(c, &c->fs, c->pick->dtbo, &o) || file_be(c, &c->fs, &o, 12, &esize) ||
	    file_be(c, &c->fs, &o, 16, &count) || file_be(c, &c->fs, &o, 20, &table) ||
	    !count || count > 1024 || (count != 1 && bi->dtbo_idx >= count) || esize < 32 || esize > 64 || table > 4096)
		return -1;
	uint32_t at = table + (count == 1 ? 0 : bi->dtbo_idx) * esize, size;
	if (file_be(c, &c->fs, &o, at, &size) || file_be(c, &c->fs, &o, at + 4, &off) ||
	    file_be(c, &c->fs, &o, off + 4, &len) || len > size ||
	    load_tree(c, &o, off, len, over, scratch))
		return -1;
	start(&l, "CUST DTBO ");
	d_(&l, len);
	x_(&l, " SUM ", sum_mem(over, len));
	out(c, &l);

	ids(c, base, blen, "  BASE ");
	ids(c, over, len, "  OVER ");
	ids(c, bi->fdt, bi->fdt_size, "  ABL  ");
	/* shown, not enforced, until the device's values have been seen */
	/* ABL takes its root IDs from the overlay, not the base */
	start(&l, "OVERLAY IDS VS ABL  ");
	s_(&l, same_id(over, len, bi->fdt, bi->fdt_size, "qcom,msm-id") &&
	       same_id(over, len, bi->fdt, bi->fdt_size, "qcom,board-id") ? "SAME" : "NOT THE SAME");
	out(c, &l);
	return 0;
}


/* from loader/stub.c: ROM words added on top of ABL's full cmdline */
#define ARGS_MAX	2048	/* arm64 COMMAND_LINE_SIZE */

/* Is the word at "w" already one of the words in "line"? */
static int has_word(uint64_t line, uint32_t len, uint64_t w, uint32_t wlen)
{
	for (uint32_t i = 0; i + wlen <= len; i++) {
		if ((i && rd8(line + i - 1) != ' ') || (i + wlen < len && rd8(line + i + wlen) != ' '))
			continue;
		uint32_t k = 0;
		while (k < wlen && rd8(line + i + k) == rd8(w + k))
			k++;
		if (k == wlen)
			return 1;
	}
	return 0;
}

/*
 * Add the words of the ROM's vendor_boot cmdline that bootargs does not have yet.
 * Returns how many were added, or -1.
 */
static int add_args(struct ctx *c, const struct plan *p, uint64_t tree, uint64_t scratch)
{
	void *t = ptr(tree);
	uint64_t h = c->buf + B_FILE, to = scratch;
	int node = fdt_path_offset(t, "/chosen"), had = 0, added = 0;
	const char *args = node < 0 ? 0 : fdt_getprop(t, node, "bootargs", &had);

	/* vendor_boot header: cmdline at 28 */
	if (!args || had < 1 || had > 0x2000 || file_block(c, &c->fs, &p->vboot, 0, h))
		return -1;
	uint32_t len = (uint32_t)had - 1;
	copy_mem(to, tree + (uint64_t)(args - (const char *)t), len);
	to += len;
	for (uint32_t i = 0; i < 2048 && rd8(h + 28 + i);) {
		uint32_t n = 0, quoted = 0;
		for (uint32_t ch; i + n < 2048 && (ch = rd8(h + 28 + i + n)) && (quoted || ch != ' '); n++)
			quoted ^= ch == '"';
		if (n && !has_word(scratch, len, h + 28 + i, n)) {
			wr8(to++, ' ');
			for (uint32_t k = 0; k < n; k++)
				wr8(to++, rd8(h + 28 + i + k));
			added++;
		}
		i += n ? n : 1;
	}
	wr8(to++, 0);
	if (added && (to - scratch > ARGS_MAX ||
		      fdt_setprop(t, node, "bootargs", ptr(scratch), (int)(to - scratch))))
		return -1;
	return added;
}


/*
 * ABL's tree: the ROM's cmdline and bootconfig on top of it. The tree is copied
 * only when the cmdline adds something. The copy goes above the DTB and overlay.
 */
static const char *load_abl_extras(struct ctx *c, const struct boot_info *bi,
				   const struct plan *p, struct own *o)
{
	uint64_t tree = p->dt + 2 * DT_MAX, scratch = p->dt + 3 * DT_MAX;
	void *t = ptr(tree);

	if (load_rom_bc(c, p, o, scratch + 0x10000))
		return "CANNOT READ VENDOR BOOTCONFIG";
	if (fdt_open_into(ptr(bi->fdt), t, DT_MAX))
		return "CANNOT COPY ABL TREE";
	int added = add_args(c, p, tree, scratch);
	if (added < 0)
		return "CMDLINE DOES NOT FIT";
	if (added)
		o->tree = tree;
	return 0;
}


/* helpers only that path used */
/* Does the root property "want" start the same in both trees? Both must have it. */
static int same_id(uint64_t a, uint64_t asize, uint64_t b, uint64_t bsize, const char *want)
{
	uint32_t x[4], y[4], n = root_read(a, asize, want, x);

	if (!n || root_read(b, bsize, want, y) != n)
		return 0;
	for (uint32_t i = 0; i < n; i++)
		if (x[i] != y[i])
			return 0;
	return 1;
}

static void ids(struct ctx *c, uint64_t dt, uint64_t size, const char *label)
{
	root_words(c, dt, size, label, "qcom,msm-id");
	root_words(c, dt, size, label, "qcom,board-id");
}

/* Copy one tree at any file offset to "to", through the scratch buffer. */
static int load_tree(struct ctx *c, const struct node *n, uint32_t off, uint32_t len,
		     uint64_t to, uint64_t scratch)
{
	uint32_t skip = off % BLOCK;

	if (len < 40 || len > DT_MAX || off > n->size || len > n->size - off ||
	    load_file(c, n, off - skip, len + skip, scratch))
		return -1;
	/* bytes only: the source is not aligned and the MMU is off */
	for (uint32_t i = 0; i < len; i++)
		wr8(to + i, rd8(scratch + skip + i));
	return be32(to) == DT_MAGIC && be32(to + 4) == len ? 0 : -1;
}

/* A big endian word at any file offset. */
static int file_be(struct ctx *c, const struct fs *f, const struct node *n, uint32_t off,
		   uint32_t *v)
{
	if (file_word(c, f, n, off, v))
		return -1;
	*v = swap32(*v);
	return 0;
}

static void root_words(struct ctx *c, uint64_t dt, uint64_t size, const char *label,
		       const char *want)
{
	struct ln l;
	uint32_t v[4], n = root_read(dt, size, want, v);

	start(&l, label);
	s_(&l, want + 5);	/* without "qcom," */
	for (uint32_t i = 0; i < n; i++)
		x_(&l, " ", v[i]);
	if (!n)
		s_(&l, " NOT FOUND");
	out(c, &l);
}
