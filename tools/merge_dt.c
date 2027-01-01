/*
 * PC or Termux only. skytool prepare-dtb builds and runs this.
 *   merge_dt base.dtb overlay.dtbo out.dtb            the tree for boot.cfg "dtb"
 *   merge_dt base.dtb overlay.dtbo abl.dtb out.dtb    also adds ABL's values, to compare
 *   merge_dt --check abl.dtb rom.dtb              would the loader take rom.dtb?
 *   merge_dt --abl-hw abl.dtb rom.dtb             copy ABL's hardware values (stock copies, experiment)
 *   merge_dt --cover abl.dtb rom.dtb              reserve in rom.dtb the firmware memory it misses
 */
#include <stdio.h>
#include <stdlib.h>
#include "merge.h"
#define CAP (2 << 20)	/* the kernel takes no larger tree */

static void *load(const char *path)
{
	FILE *f = fopen(path, "rb");
	char *b = calloc(1, CAP);
	size_t n = f && b ? fread(b, 1, CAP, f) : 0;

	if (f)
		fclose(f);
	if (n < 40 || fdt_check_header(b) || fdt_totalsize(b) > n) {
		fprintf(stderr, "STOP: %s is not a whole device tree\n", path);
		exit(1);
	}
	return b;
}

/* What load_own in loader/stub.c refuses, as far as it can be known before boot. */
static int check(const char *abl_path, const char *tree_path)
{
	void *abl = load(abl_path), *tree = load(tree_path);
	uint64_t bad = 0;

	if (sky_layout_ok(tree, fdt_totalsize(tree)) ||
	    fdt_open_into(tree, tree, CAP) || sky_fixup(tree, abl)) {
		fprintf(stderr, "STOP: the loader could not add ABL's values to this tree\n");
		return 1;
	}
	if (sky_reserved_covers(tree, abl, &bad)) {
		fprintf(stderr, "STOP: the ROM tree does not reserve firmware memory at 0x%llx\n",
			(unsigned long long)bad);
		return 1;
	}
	return 0;
}

/* Add a no-map node for each part of ABL's no-map regions that the tree leaves free. */
static int cover(const char *abl_path, const char *tree_path)
{
	void *abl = load(abl_path), *tree = load(tree_path), *tmp = malloc(CAP);
	uint64_t bad = 0;

	if (!tmp || sky_layout_ok(tree, fdt_totalsize(tree)) || fdt_open_into(tree, tree, CAP))
		return 0;	/* --check says why */
	for (int added = 0; added < 32; added++) {
		if (fdt_open_into(tree, tmp, CAP) || sky_fixup(tmp, abl) ||
		    !sky_reserved_covers(tmp, abl, &bad))
			break;
		/* the gap ends where ABL's region does, or where one of the tree's begins */
		const void *t[2] = { abl, tmp };
		uint64_t end = 0, next = UINT64_MAX;
		for (int i = 0; i < 2; i++) {
			int top = fdt_path_offset(t[i], "/reserved-memory"), node;
			if (top < 0)
				goto out;
			fdt_for_each_subnode(node, t[i], top) {
				int len;
				const char *reg = fdt_getprop(t[i], node, "reg", &len);
				for (int at = 0; reg && at + 16 <= len; at += 16) {
					uint64_t from = fdt64_ld((const fdt64_t *)(reg + at));
					uint64_t to = from + fdt64_ld((const fdt64_t *)(reg + at + 8));
					if (!i && fdt_getprop(abl, node, "no-map", 0) && from <= bad && bad < to)
						end = to;
					if (i && from > bad && from < next)
						next = from;
				}
			}
		}
		if (next < end)
			end = next;
		char name[32];
		snprintf(name, sizeof name, "sky-fw@%llx", (unsigned long long)bad);
		int node = fdt_add_subnode(tree, fdt_path_offset(tree, "/reserved-memory"), name);
		if (end <= bad || node < 0 || fdt_appendprop_u64(tree, node, "reg", bad) ||
		    fdt_appendprop_u64(tree, node, "reg", end - bad) ||
		    fdt_setprop(tree, node, "no-map", NULL, 0))
			break;
		printf("reserved firmware memory 0x%llx-0x%llx\n", (unsigned long long)bad,
		       (unsigned long long)end);
	}
out:
	if (fdt_pack(tree))
		return 1;
	FILE *f = fopen(tree_path, "wb");
	if (!f || fwrite(tree, 1, fdt_totalsize(tree), f) != fdt_totalsize(tree) || fclose(f)) {
		perror(tree_path);
		return 1;
	}
	return 0;
}

#define MDP "/soc/qcom,mdss_mdp@ae00000"
#define VCM MDP "/qcom,sde-sspp-vig-blocks/vcm@0"

/* Driver settings ABL puts in the running tree. Prints each one that differed. */
static int abl_hw(const char *abl_path, const char *tree_path)
{
	static const char *const hw[][2] = {
		{ "/firmware/qcom_scm", "compatible" }, { "/firmware/qcom_scm", "interrupts" },
		{ "/firmware/qcom_scm", "qcom,max-queues" },
		{ "/soc/qcom,wdt@17410000", "status" }, { "/soc/timer", "always-on" },
		{ MDP, "qcom,sde-qseed-scalar-version" }, { MDP, "qcom,sde-qseed-sw-lib-rev" },
		{ MDP, "qcom,sde-sspp-qseed-off" },
		{ VCM, "qcom,sde-vig-qseed-off" }, { VCM, "qcom,sde-vig-qseed-size" },
	};
	void *abl = load(abl_path), *tree = load(tree_path);
	int changed = 0;

	if (fdt_open_into(tree, tree, CAP))
		return 1;
	for (size_t i = 0; i < sizeof hw / sizeof *hw; i++) {
		int from = fdt_path_offset(abl, hw[i][0]), to = fdt_path_offset(tree, hw[i][0]);
		int n = 0, m = 0;
		const void *v = from < 0 ? NULL : fdt_getprop(abl, from, hw[i][1], &n);

		if (!v || to < 0)
			continue;
		const void *old = fdt_getprop(tree, to, hw[i][1], &m);
		if (old && m == n && !memcmp(old, v, n))
			continue;
		if (fdt_setprop(tree, to, hw[i][1], v, n))
			return 1;
		printf("ABL value copied: %s %s\n", hw[i][0], hw[i][1]);
		changed++;
	}
	printf("ABL hardware values that differed: %d\n", changed);
	if (fdt_pack(tree))
		return 1;
	FILE *f = fopen(tree_path, "wb");
	if (!f || fwrite(tree, 1, fdt_totalsize(tree), f) != fdt_totalsize(tree) || fclose(f)) {
		perror(tree_path);
		return 1;
	}
	return 0;
}

int main(int argc, char **argv)
{
	if (argc == 4 && !strcmp(argv[1], "--abl-hw"))
		return abl_hw(argv[2], argv[3]);
	if (argc == 4 && !strcmp(argv[1], "--cover"))
		return cover(argv[2], argv[3]);
	if (argc == 4 && !strcmp(argv[1], "--check"))
		return check(argv[2], argv[3]);
	if (argc != 4 && argc != 5) {
		fprintf(stderr, "usage: merge_dt base.dtb overlay.dtbo [abl.dtb] out.dtb\n");
		return 2;
	}
	void *out = malloc(CAP);
	int err = sky_prepare(out, CAP, load(argv[1]), load(argv[2]));
	if (!err && argc == 5) {
		err = fdt_open_into(out, out, CAP);
		if (!err)
			err = sky_fixup(out, load(argv[3]));
		if (!err)
			err = fdt_pack(out);
	}
	if (err) {
		fprintf(stderr, "STOP: %s\n", fdt_strerror(err));
		return 1;
	}
	const char *to = argv[argc - 1];
	FILE *f = fopen(to, "wb");
	if (!f || fwrite(out, 1, fdt_totalsize(out), f) != fdt_totalsize(out) || fclose(f)) {
		perror(to);
		return 1;
	}
	return 0;
}
