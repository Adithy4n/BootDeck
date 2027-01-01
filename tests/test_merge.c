/* sky_prepare and sky_fixup on small trees made with libfdt. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
/* Newer glibc makes these macros, which breaks libfdt_env.h's declarations. */
#undef memchr
#undef strchr
#undef strrchr
#include <libfdt.h>
#include "merge.h"

static char base[4096], ov[4096], abl[4096], out[16384];

static void empty(void *t, int size)
{
	assert(!fdt_create(t, size) && !fdt_finish_reservemap(t));
	assert(!fdt_begin_node(t, "") && !fdt_end_node(t) && !fdt_finish(t));
	assert(!fdt_open_into(t, t, size));
}
static void str(void *t, const char *path, const char *name, const char *val)
{
	assert(!fdt_setprop_string(t, fdt_path_offset(t, path), name, val));
}
static void node(void *t, const char *parent, const char *name)
{
	assert(fdt_add_subnode(t, fdt_path_offset(t, parent), name) > 0);
}
/* prepare then fixup, as the tool and the loader do between them */
static int sky_merge(void *to, int cap, const void *b, void *o, const void *from)
{
	int err = sky_prepare(to, cap, b, o);

	if (!err)
		err = fdt_open_into(to, to, cap);
	return err ? err : sky_fixup(to, from);
}
static const char *get(const char *path, const char *name)
{
	int n = fdt_path_offset(out, path);
	return n < 0 ? 0 : fdt_getprop(out, n, name, 0);
}

int main(void)
{
	empty(base, sizeof base);
	empty(ov, sizeof ov);
	empty(abl, sizeof abl);
	str(base, "/", "model", "rom");
	node(base, "/", "chosen");
	node(base, "/", "memory");
	node(base, "/", "keep");
	str(base, "/keep", "status", "rom");
	node(ov, "/", "fragment@0");
	str(ov, "/fragment@0", "target-path", "/keep");
	node(ov, "/fragment@0", "__overlay__");
	str(ov, "/fragment@0/__overlay__", "added", "overlay");
	static char spare[4096];
	memcpy(spare, ov, sizeof ov);
	str(abl, "/", "model", "abl");
	node(abl, "/", "chosen");
	str(abl, "/chosen", "bootargs", "from abl");
	node(abl, "/", "memory");
	str(abl, "/memory", "reg", "ram");
	node(abl, "/", "hypervisor");
	node(abl, "/hypervisor", "vm");
	str(abl, "/hypervisor/vm", "compatible", "gunyah");
	str(abl, "/hypervisor/vm", "phandle", "abc");
	node(abl, "/", "keep");
	str(abl, "/keep", "status", "abl");

	node(abl, "/", "soc");
	node(abl, "/soc", "timer");
	str(abl, "/soc/timer", "always-on", "yes");
	node(base, "/", "soc");
	node(base, "/soc", "timer");

	assert(!sky_merge(out, sizeof out, base, ov, abl));
	assert(!strcmp(get("/soc/timer", "always-on"), "yes"));	/* ABL's */
	assert(!strcmp(get("/", "model"), "abl"));
	assert(!strcmp(get("/chosen", "bootargs"), "from abl"));
	assert(!strcmp(get("/memory", "reg"), "ram"));
	assert(!strcmp(get("/hypervisor/vm", "compatible"), "gunyah"));
	assert(!get("/hypervisor/vm", "phandle"));
	assert(!strcmp(get("/keep", "status"), "rom"));
	assert(!strcmp(get("/keep", "added"), "overlay"));

	/* bootargs: ABL's without the main ROM's words, then the ROM's own */
	static char args[2048], dst[2048];
	str(abl, "/chosen", "bootargs", "fw.x=1 main.a q=\"two words\"");
	str(out, "/chosen", "bootargs", "tree.own=1");
	const char *drop = "a main.a\nk androidboot.z\na q=\"two words\"\n";
	assert(!sky_args(out, abl, drop, strlen(drop), "boot.own", 9, "ven.own fw.x=1", 15, args, sizeof args));
	assert(!strcmp(get("/chosen", "bootargs"), "fw.x=1 tree.own=1 boot.own ven.own"));
	assert(sky_args(out, abl, "", 0, "", 0, "long.word", 10, dst, 8) == -1);

	/* the ROM's overlay names the board, as ABL does with the main ROM's */
	memcpy(ov, spare, sizeof ov);
	str(ov, "/", "model", "rom overlay");
	assert(!sky_prepare(out, sizeof out, base, ov));
	assert(!strcmp(get("/", "model"), "rom overlay"));

	/* a tree that was not prepared is refused */
	assert(sky_fixup(base, abl) == -FDT_ERR_BADMAGIC);

	/* firmware memory: every no-map region of ABL must be reserved */
	static char a[4096], r[4096];
	fdt64_t two[2];
	uint64_t bad = 0;
	empty(a, sizeof a);
	empty(r, sizeof r);
	node(a, "/", "reserved-memory");
	node(a, "/reserved-memory", "tz");
	two[0] = cpu_to_fdt64(0x1000);
	two[1] = cpu_to_fdt64(0x2000);
	int n = fdt_path_offset(a, "/reserved-memory/tz");
	assert(!fdt_setprop(a, n, "reg", two, 16) && !fdt_setprop(a, n, "no-map", "", 0));
	node(r, "/", "reserved-memory");
	assert(sky_reserved_covers(r, a, &bad) && bad == 0x1000);
	node(r, "/reserved-memory", "one");
	n = fdt_path_offset(r, "/reserved-memory/one");
	two[1] = cpu_to_fdt64(0x1000);
	assert(!fdt_setprop(r, n, "reg", two, 16));
	assert(sky_reserved_covers(r, a, &bad) && bad == 0x2000);	/* half */
	node(r, "/reserved-memory", "two");
	n = fdt_path_offset(r, "/reserved-memory/two");
	two[0] = cpu_to_fdt64(0x2000);
	assert(!fdt_setprop(r, n, "reg", two, 16));
	assert(!sky_reserved_covers(r, a, &bad));
	assert(sky_reserved_hits(r, 0x2fff, 0x4000) && !sky_reserved_hits(r, 0x3000, 0x4000));

	memcpy(ov, spare, sizeof ov);
	assert(sky_merge(out, 100, base, ov, abl) < 0);	/* no room */
	memcpy(ov, spare, sizeof ov);
	memset(abl + 40, 0xff, 64);				/* damaged ABL tree */
	assert(sky_merge(out, sizeof out, base, ov, abl) < 0);
	puts("merge: ok");
	return 0;
}
