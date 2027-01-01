/* Runs loader/stub.c on the PC with a fake clock, buttons and SPMI registers. -DDEVICE_PIPA: the pipa loader. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* Newer glibc makes these macros, which breaks libfdt_env.h's declarations. */
#undef memchr
#undef strchr
#undef strrchr

#define HOST_TEST
static uint64_t t;			/* 1 tick = 1 ms */
static uint32_t ver, colour, last_cmd, last_block, s2cr_read;
static struct { uint64_t from, to; } up, vdown, pwr;
#define HELD(k) (t >= k.from && t < k.to)

static uint64_t tick_hz(void) { return 1000; }
#ifdef USERDEBUG
/* the panel: what is on it, and how it looked 2.5 s after the start */
#ifdef DEVICE_PIPA
#define FB_AT	0x9c000000u
#define FB_WIDE	1800
#define FB_PIXELS	(1800 * 2880)
#else
#define FB_AT	0xb8000000u
#define FB_WIDE	1080
#define FB_PIXELS	(1080 * 2460)
#endif
static uint32_t fb[FB_PIXELS], shot[FB_PIXELS];
#endif
static uint64_t ticks(void)
{
#ifdef USERDEBUG
	if (t == 2500)
		memcpy(shot, fb, sizeof fb);
#endif
	return t++;
}
#define UTRL	0xfe93b000u
#define DMA	0x90000000u
#define DTB	0x98000000u
#define INITRD	0xa0000000u
#define CUST_LBA	0x1000u
#define BUF_WORDS	(0x1d000 / 4)
static uint32_t rtc;			/* the PMIC's clock */
static uint32_t sctlr, list[1024], doorbell, reads, cleared;
static uint32_t buf[BUF_WORDS] __attribute__((aligned(8)));
static uint32_t dtb[1024] __attribute__((aligned(8))), initrd[8192];
#define WIN	0xc0000000u		/* free RAM the loader may fill */
#define WIN_SIZE	0x4000000u
static uint32_t win[WIN_SIZE / 4] __attribute__((aligned(8)));
static uint64_t jumped, jump_dtb;
static FILE *cust;
static uint32_t cust_blocks;
static int mode = 0x11, wakes;
static int silent, refuse;	/* refuse: CHECK CONDITIONs left to give */
static char screen[20000];
static void cache_flush(uint64_t a) { (void)a; }
static void barrier(void) { }
static uint64_t dma_base(void) { return DMA - 0x10; }	/* must round up */
static void *mem(uint64_t a) { return (char *)buf + (a - DMA); }
static uint32_t cur_el(void) { return 1; }
static uint64_t icache_on(void) { return 0; }
static void icache_back(uint64_t old) { (void)old; }
static uint32_t cache_line(void) { return 64; }
static void screen_log(const char *s)
{
	if (strlen(screen) + 80 < sizeof(screen)) {
		strcat(screen, s);
		strcat(screen, "\n");
	}
}

static uint8_t *at(uint64_t a, uint32_t n)
{
	if (a >= DMA && a + n <= DMA + sizeof(buf))
		return (uint8_t *)buf + (a - DMA);
	if (a >= WIN && a + n <= WIN + (uint64_t)WIN_SIZE)
		return (uint8_t *)win + (a - WIN);
	if (a >= DTB && a + n <= DTB + sizeof(dtb))
		return (uint8_t *)dtb + (a - DTB);
	return 0;
}
static void *ptr(uint64_t a) { void *p = at(a, 1); assert(p); return p; }
static void enter_kernel(uint64_t kernel, uint64_t fdt) { jumped = kernel; jump_dtb = fdt; }
static void be32_put(uint8_t *p, uint32_t v)
{
	p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v;
}
static void le32_put(uint8_t *p, uint32_t v) { memcpy(p, &v, 4); }

static void gpt_entry(uint8_t *e, const char *name, uint32_t first, uint32_t n)
{
	le32_put(e + 32, first);
	le32_put(e + 40, first + n - 1);
	for (int i = 0; name[i]; i++)
		e[56 + 2 * i] = name[i];
}

/*
 * The fake device. LUN 0 holds cust (partition 8), LUN 4 the boot partitions.
 * Any opcode that could write fails the test.
 */
static void command(void)
{
	uint32_t *d = list + 31 * 8;
	uint8_t *c = (uint8_t *)buf, *rsp = c + 512;
	assert(d[4] == DMA);
	if (c[0] == 0x16) {			/* query: read only */
		assert(d[0] == 0x11000000 && c[5] == 1 && (c[12] == 3 || c[12] == 5));
		if (silent)
			return;
		rsp[0] = 0x36;
		be32_put(rsp + 20, c[13] == 2 ? mode : 1);
		d[2] = 0;
		doorbell = 0;
		return;
	}
	assert(c[0] == 0x01);
	uint8_t lun = c[2], op = c[16];
	assert(op == 0x00 || op == 0x12 || op == 0x1b || op == 0x25 || op == 0x28);
	if (silent)
		return;
	d[2] = 0;
	doorbell = 0;
	uint8_t *data = 0;
	uint32_t bytes = (uint32_t)c[12] << 24 | c[13] << 16 | c[14] << 8 | c[15];
	if (bytes) {
		assert(d[0] == 0x15000000 && c[1] == 0x40 && buf[259] == bytes - 1);
		/* into our buffers or the free window, nowhere else */
		assert(!(buf[256] & 3) && buf[256] >= DMA + 4096 && bytes <= 0x40000);
		assert(buf[256] + bytes <= DMA + 0x1a000 || buf[256] >= WIN);
		data = at(buf[256], bytes);
		assert(data);
		memset(data, 0, bytes);
	}
	if (op == 0x1b) {			/* wake: device LUN, active */
		assert(lun == 0xd0 && c[20] == 0x10 && !bytes);
		wakes++;
		mode = 0x11;
		return;
	}
	int key = 0, asc = 0;
	if (lun != 0xd0 && mode != 0x11 && (op == 0x00 || op == 0x28 || op == 0x25))
		key = 2;
	else if (refuse && op == 0x28) {
		refuse--;
		key = 6;
		asc = 0x29;
	} else if (lun != 0 && lun != 4 && lun != 0xd0)
		key = 5;
	if (key) {
		rsp[7] = 2;
		rsp[34 + 2] = key;
		rsp[34 + 12] = asc;
		return;
	}
	if (op == 0x12)
		memcpy(data + 8, "FAKE    UFS DEVICE      0100", 28);
	if (op == 0x25) {
		be32_put(data, 0xffffff);
		be32_put(data + 4, 4096);
	}
	if (op != 0x28)
		return;
	uint32_t lba = (uint32_t)c[18] << 24 | c[19] << 16 | c[20] << 8 | c[21];
	uint32_t n = (uint32_t)c[23] << 8 | c[24];
	assert(n && n * 4096 == bytes);
	reads++;
	if (lba == 1) {
		memcpy(data, "EFI PART", 8);
		data[72] = 2; data[80] = 128; data[84] = 128;
	} else if (lba == 2) {
		if (lun == 0)
			gpt_entry(data + 128 * 7, "cust", CUST_LBA, cust_blocks);
		else {
			gpt_entry(data, "boot_a", 100, 10);
			gpt_entry(data + 128, "vendor_boot_a", 200, 10);
			gpt_entry(data + 256, "dtbo_a", 300, 10);
		}
	} else if (lun == 0 && lba >= CUST_LBA && lba < CUST_LBA + cust_blocks) {
		assert(!fseek(cust, (long)(lba - CUST_LBA) * 4096, SEEK_SET));
		assert(fread(data, 4096, n, cust) == n);
	}
}
static uint32_t rd32(uint64_t a)
{
	uint32_t apid = 5;
	(void)apid;
#ifndef DEVICE_PIPA
	uint64_t ch = 0x0c440000 + (ver >= 0x70000000u ? 0x20 : 0x80) * apid;
#endif
	assert(!(a & 3));
#ifdef USERDEBUG
	if (a >= FB_AT && a < FB_AT + sizeof fb) return fb[(a - FB_AT) / 4];
#endif
	if (a >= UTRL && a < UTRL + sizeof(list)) return list[(a - UTRL) / 4];
	if (a >= DMA && a < DMA + sizeof(buf)) return buf[(a - DMA) / 4];
	if (a >= DTB && a < DTB + sizeof(dtb)) return dtb[(a - DTB) / 4];
	if (a >= INITRD && a < INITRD + sizeof(initrd)) return initrd[(a - INITRD) / 4];
	if (a >= WIN && a < WIN + (uint64_t)WIN_SIZE) return win[(a - WIN) / 4];
#ifdef DEVICE_PIPA
	/* arbiter v5: channel 5 is the power keys (SID 0, 0x08), channel 6 PM8150 GPIO 6 (0xc5) */
	assert(a < 0x15000000 || a >= 0x15100000);	/* the SMMU is not touched */
	if (a == 0x0c440000) return ver;
	if (a == 0x0c440004) return 16;
	if (a == 0x0c440900 + 4 * 5) return 0x008 << 8;
	if (a == 0x0c440900 + 4 * 6) return 0x0c5 << 8;
	if (a == 0x0c440900 + 4 * 7) return 0x060 << 8;
	if (a == 0x0e600000 + 0x80 * 7 + 0x08) return 1;
	if (a == 0x0e600000 + 0x80 * 7 + 0x18) return rtc;
	if (a == 0x0e600000 + 0x80 * 5 + 0x08 || a == 0x0e600000 + 0x80 * 6 + 0x08) return 1;
	if (a == 0x0e600000 + 0x80 * 5 + 0x18) return HELD(pwr) | (HELD(vdown) << 1);
	if (a == 0x0e600000 + 0x80 * 6 + 0x18) return !HELD(up);
#else
	if (a == 0x15000020) return 8;
	if (a == 0x15000808) return 0x80000580;	/* stream match 2 is UFS */
	if (a == 0x15000c08) { s2cr_read = 1; return 0x00000002; }
	if (a == 0x15000024) return 0x6000004f;
	if (a == 0x15082000) return sctlr;
#endif
	if (a == 0x01d84008) return 0x00000300;
	if (a == 0x01d84030) return 0x10f;
	if (a == 0x01d84034 || a == 0x01d84060) return 1;
	if (a == 0x01d84050) return UTRL;
	if (a == 0x01d84058) return doorbell;
#ifndef DEVICE_PIPA
	if (a == 0x0F135004) return !HELD(up);
	if (a == 0x0c400000) return ver;
	if (a == 0x0c400004) return 16;
	if (a == 0x0c400000 + (ver >= 0x70000000u ? 0x2000 : 0x900) + 4 * apid)
		return 0x013 << 8;
	if (a == 0x0c400000 + (ver >= 0x70000000u ? 0x2000 : 0x900) + 4 * 7) return 0x061 << 8;
	uint64_t clock = 0x0c440000 + (ver >= 0x70000000u ? 0x20 : 0x80) * 7;
	if (a == clock + 0x08) return 1;
	if (a == clock + 0x18) return rtc;
	if (a == ch + 0x08) return 1;
	if (a == ch + 0x18) return (HELD(vdown) << 6) | (HELD(pwr) << 7);
#endif
	return 0;
}
static uint64_t rd64(uint64_t a) { assert(!(a & 7)); return rd32(a) | (uint64_t)rd32(a + 4) << 32; }
static void wr32(uint64_t a, uint32_t v);
static void wr64(uint64_t a, uint64_t v) { assert(!(a & 7)); wr32(a, (uint32_t)v); wr32(a + 4, v >> 32); }
static void copy_fast(uint64_t to, uint64_t from, uint32_t n)
{
	assert(!(n & 63) && !((to | from) & 7));
	for (; n; n -= 8, to += 8, from += 8)
		wr64(to, rd64(from));
}
static void wr32(uint64_t a, uint32_t v)
{
#ifdef USERDEBUG
	if (a >= FB_AT && a < FB_AT + 4ull * FB_PIXELS) { fb[(a - FB_AT) / 4] = v; return; }
#endif
#ifdef DEVICE_PIPA
	if (a >= 0x9c000000 && a < 0x9c000000 + 4 * 1800 * 2880) {	/* the panel, and no more */
		assert(!(a & 3));
		return;
	}
#else
	if (a >= 0xb8000000 && a < 0xb8000000 + 4 * 1080 * 2460) {	/* the same */
		if (a < 0xb8000000 + 4 * 1080 * 200) colour = v;	/* band, not the bar */
		else if (a == 0xb8000000 + 4 * (484 * 1080 + 60)) last_block = v;	/* first block */
		return;
	}
#endif
	assert(!(a & 3));
	if (at(a, 4)) { memcpy(at(a, 4), &v, 4); return; }
	/* only slot 31 of the bootloader's list */
	if (a >= UTRL + 31 * 32 && a < UTRL + 32 * 32) { list[(a - UTRL) / 4] = v; return; }
	if (a == 0x01d84058) { assert(v == 1u << 31); doorbell = v; command(); return; }
	if (a == 0x01d8405c) { assert(v == ~(1u << 31)); doorbell = 0; cleared++; return; }
	/* the only other writes allowed: a one-byte read of PON_RT_STS, a four-byte read of the clock */
#ifdef DEVICE_PIPA
	if (a == 0x0e600000 + 0x80 * 7) { assert(v == 0x68000483); return; }
	assert(a == 0x0e600000 + 0x80 * 5 || a == 0x0e600000 + 0x80 * 6);
	assert(v == 0x68000100);
#else
	assert(a >= 0x0c440000 && a < 0x0c4c0000);
	assert(v == (a == 0x0c440000 + (ver >= 0x70000000u ? 0x20 : 0x80) * 7 ? 0x08000483u : 0x08000100u));
#endif
	last_cmd = v;
}
static void wr8(uint64_t a, uint32_t v)
{
	assert(a >= WIN && at(a, 1));
	*at(a, 1) = (uint8_t)v;
}
#include "../loader/stub.c"

static void load(const char *dir, const char *name, void *to, size_t max)
{
	char p[512];
	snprintf(p, sizeof p, "%s/%s", dir, name);
	FILE *f = fopen(p, "rb");
	assert(f);
	assert(fread(to, 1, max, f) > 0);
	fclose(f);
}
static void has(const char *s)
{
	if (!strstr(screen, s)) {
		fprintf(stderr, "missing \"%s\" in:\n%s", s, screen);
		assert(0);
	}
}

#ifndef DEVICE_PIPA
/* After a fallback: the main ramdisk, moved, with only the reason added. */
static void logged(const uint8_t *before, const char *why)
{
	const uint8_t *now = (const uint8_t *)dtb;
	uint32_t a = 0, b = 0;
	for (unsigned i = 0; i < sizeof dtb / 4; i++) {
		uint32_t v = swap32(dtb[i]);
		if (memcmp(now + 4 * i, before + 4 * i, 4) && v >= WIN && v < WIN + WIN_SIZE) {
			if (!a) a = v; else b = v;
		}
	}
	assert(a && b > a);
	uint32_t old_len, len, sum, got = 0, size = sizeof initrd;
	const uint8_t *src = (const uint8_t *)initrd;
	while (size && memcmp(src + size - 12, "#BOOTCONFIG\n", 12))
		size--;
	assert(size);
	memcpy(&old_len, src + size - 20, 4);
	uint32_t pre = size - 20 - old_len;
	assert(!memcmp(at(a, pre), src, pre));
	memcpy(&len, at(b - 20, 4), 4);
	memcpy(&sum, at(b - 16, 4), 4);
	assert(!memcmp(at(b - 12, 12), "#BOOTCONFIG\n", 12) && a + pre + len + 20 == b);
	const uint8_t *bc = at(a + pre, len);
	for (uint32_t i = 0; i < len; i++)
		got += bc[i];
	assert(got == sum);
	while (old_len && !src[pre + old_len - 1])
		old_len--;
	size_t mark = strlen(why);	/* first, so no NUL in ABL's text can hide it */
	assert(len >= mark + old_len && !memcmp(bc, why, mark));
	assert(!memcmp(bc + mark, src + pre, old_len));	/* every original byte kept */
	assert(memmem(bc, len, why, strlen(why)));
	assert(!memmem(bc, len, "sky_loader=rom", 14));
}
#endif

static uint32_t run(uint32_t v, uint64_t uf, uint64_t ut, uint64_t df, uint64_t dt,
		    uint64_t pf, uint64_t pt)
{
	t = 0; ver = v;
	up.from = uf; up.to = ut; vdown.from = df; vdown.to = dt; pwr.from = pf; pwr.to = pt;
	stub_main(DTB);
	return colour;
}

#ifdef USERDEBUG
static void logo(void)
{
	for (uint32_t i = 0; i < FB_PIXELS; i++)
		fb[i] = i * 2654435761u;
	memset(shot, 0, sizeof shot); memset(win, 0, sizeof win);
	screen[0] = 0; jumped = 0;
}
static int is_logo(void)
{
	for (uint32_t i = 0; i < FB_PIXELS; i++)
		if (fb[i] != i * 2654435761u)
			return 0;
	return 1;
}
/* The menu covers the whole panel, and its left and right, and its top and bottom, margins are alike. */
static void fills_panel(void)
{
	uint32_t high = FB_PIXELS / FB_WIDE, left = FB_WIDE, right = 0, top = high, bottom = 0;
	for (uint32_t y = 0; y < high; y++)
		for (uint32_t x = 0; x < FB_WIDE; x++) {
			uint32_t v = shot[y * FB_WIDE + x];
			assert(v != (y * FB_WIDE + x) * 2654435761u);	/* nothing of the logo is left */
			if (v == shot[y * FB_WIDE])	/* the background of this row */
				continue;
			if (x < left) left = x;
			if (x > right) right = x;
			if (y < top) top = y;
			if (y > bottom) bottom = y;
		}
	assert(left < FB_WIDE / 15 && FB_WIDE - 1 - right <= left + 1);
	assert(top < high / 10 && high - 1 - bottom < high / 30);
}
/* The build that goes on the phone: a menu, then only the logo again. argv: fixtures, image for the picture */
int main(int argc, char **argv)
{
	char path[512];
	static uint8_t before[sizeof dtb];
	assert(argc > 1);
	load(argv[1], "dtb.bin", dtb, sizeof dtb);
	load(argv[1], "initrd.bin", initrd, sizeof initrd);
#ifdef DEVICE_PIPA
	assert(!fdt_open_into(dtb, dtb, sizeof dtb));
	assert(!fdt_setprop_string(dtb, fdt_path_offset(dtb, "/chosen"), "bootargs",
				   "androidboot.force_normal_boot=1 androidboot.slot_suffix=_b"));
	const char *img = "pipa_612";
#else
	const char *img = "cust";
#endif
	memcpy(before, dtb, sizeof dtb);
	cust_blocks = 64 * 256;
	snprintf(path, sizeof path, "%s/%s.img", argv[1], img);
	cust = fopen(path, "rb");
	assert(cust);
	logo();
	run(0x50000000u, 2700, 2900, 2000, 2200, 0, 0);	/* menu, then Volume Up within the 3 s of a direct menu: main ROM */
	assert(!jumped && is_logo() && memcmp(shot, fb, sizeof fb));
	fills_panel();
	if (argc > 2) {
		FILE *f = fopen(argv[2], "wb");
		assert(f);
#ifdef DEVICE_PIPA
		fprintf(f, "P6 1800 2880 255\n");
#else
		fprintf(f, "P6 1080 2460 255\n");
#endif
		for (uint32_t i = 0; i < FB_PIXELS; i++)
			fputc(shot[i] >> 16, f), fputc(shot[i] >> 8, f), fputc(shot[i], f);
		fclose(f);
	}
#ifdef DEVICE_PIPA
	logo();
	run(0x50000000u, 0, 0, 0, 0, 0, 0);	/* direct: the ROM */
#else
	logo();
	run(0x70000000u, 3300, 90000, 2000, 2200, 3000, 3200);	/* pick the ROM; Volume Up is too late */
#endif
	assert(jumped && is_logo());
#ifndef DEVICE_PIPA
	fclose(cust);
	snprintf(path, sizeof path, "%s/cust_badsum.img", argv[1]);
	cust = fopen(path, "rb");
	assert(cust);
	memcpy(dtb, before, sizeof dtb);
	logo();
	run(0x70000000u, 0, 0, 0, 0, 0, 0);	/* a failure is shown */
	assert(!jumped && !is_logo());
#endif
	puts("stub picture: ok");
	return 0;
}
#elif defined DEVICE_PIPA
static void args(const char *line)
{
	assert(!fdt_setprop_string(dtb, fdt_path_offset(dtb, "/chosen"), "bootargs", line));
}
static void use(const char *dir, const char *name)
{
	char path[512];
	snprintf(path, sizeof path, "%s/%s.img", dir, name);
	if (cust)
		fclose(cust);
	cust = fopen(path, "rb");
	assert(cust);
	screen[0] = 0; jumped = jump_dtb = 0; reads = 0;
	memset(win, 0, sizeof win);
}

/* boot header v3: no bootconfig, everything is on the command line */
int main(int argc, char **argv)
{
	assert(argc > 1);
	const char *dir = argv[1];
	static uint8_t before[sizeof dtb], want_k[0x234000], want_rd[0x8000];
	const uint32_t v5 = 0x50000000u, n = 5000 + 4096;

	load(dir, "dtb.bin", dtb, sizeof dtb);
	load(dir, "initrd.bin", initrd, sizeof initrd);
	load(dir, "kernel.bin", want_k, sizeof want_k);
	load(dir, "ramdisks.bin", want_rd, sizeof want_rd);
	cust_blocks = 64 * 256;
	assert(!fdt_open_into(dtb, dtb, sizeof dtb));
	args("abl.args=1 androidboot.force_normal_boot=1 androidboot.slot_suffix=_b "
	     "androidboot.init_fatal_reboot_target=recovery");
	memcpy(before, dtb, sizeof dtb);

	/* kernel 4.19 (branch in word 0, text offset 0x80000), then 6.12 */
	static const struct { const char *img; uint32_t at; } good[] = {
		{ "pipa_419", 0xc0280000u }, { "pipa_612", 0xc0200000u },
	};
	for (int i = 0; i < 2; i++) {
		use(dir, good[i].img);
		run(v5, 0, 0, 0, 0, 0, 0);
		if (argc > 2)
			fputs(screen, stdout);
		has("LOADER FOR PIPA"); has("CUST OK EXT4 OK CFG OK IMAGES OK"); has("DIRECT: rom");
		if (jumped != good[i].at) {
			fprintf(stderr, "%s: jumped to %llx\n%s", good[i].img, (unsigned long long)jumped, screen);
			assert(0);
		}
		assert(!memcmp(at(jumped + 64, sizeof want_k - 64), want_k + 64, sizeof want_k - 64));
		assert(!memcmp(dtb, before, sizeof dtb));	/* ABL's tree untouched */
		const void *t = ptr(jump_dtb);
		int node = fdt_path_offset(t, "/chosen");
		const char *line = fdt_getprop(t, node, "bootargs", 0);
		assert(!fdt_check_header(t) && line);
		if (strcmp(line, "abl.args=1 androidboot.force_normal_boot=1 androidboot.slot_suffix=_b "
				 "androidboot.sky_loader=rom androidboot.sky_build=v0.14 "
				 "androidboot.sky_tree=own rom.only=1 console=ttyMSM0")) {
			fprintf(stderr, "bootargs: %s\n", line);
			assert(0);
		}
		uint64_t from = fdt64_ld(fdt_getprop(t, node, "linux,initrd-start", 0));
		uint64_t to = fdt64_ld(fdt_getprop(t, node, "linux,initrd-end", 0));
		assert(from >= jumped + sizeof want_k && to == from + n);	/* and no bootconfig after it */
		assert(!memcmp(at(from, n), want_rd, n));
	}

	/* all of these must start the main ROM and leave its device tree alone */
	use(dir, "pipa_612");
	run(v5, 1000, 1200, 0, 0, 0, 0);	/* tap Volume Up */
	assert(!jumped && !memcmp(dtb, before, sizeof dtb));
	use(dir, "pipa_612");
	run(0x30000000u, 0, 0, 0, 0, 0, 0);	/* the buttons cannot be read */
	has("VOLUME UP CANNOT BE READ"); assert(!jumped);
	memcpy(dtb, before, sizeof dtb);
	use(dir, "cust_own");			/* v4 images are not for this phone */
	run(v5, 0, 0, 0, 0, 0, 0);
	assert(!jumped);
	memcpy(dtb, before, sizeof dtb);
	static const char *const other[] = {	/* recovery and fastbootd use the same kernel */
		"abl.args=1", "androidboot.force_normal_boot=0", "xandroidboot.force_normal_boot=1",
		"androidboot.force_normal_boot=10",
	};
	for (unsigned i = 0; i < sizeof other / sizeof *other; i++) {
		args(other[i]);
		use(dir, "pipa_612");
		run(v5, 0, 0, 0, 0, 2000, 2200);
		has("NOT A NORMAL BOOT"); assert(!jumped && !reads);
	}
	/* boot once works here too, and never for a recovery boot */
	args("androidboot.force_normal_boot=1 androidboot.slot_suffix=_b");
	rtc = 1030;
	use(dir, "pipa_once");
	run(v5, 0, 0, 0, 0, 0, 0);
	has("ONCE      CLOCK 1030 IN 1000 TO 1060"); assert(jumped); assert(t < 5000);
	args("abl.args=1"); use(dir, "pipa_once");
	run(v5, 0, 0, 0, 0, 0, 0); assert(!jumped && !reads);
	puts("stub (pipa): ok");

	return 0;
}
#else
int main(int argc, char **argv)
{
	assert(argc > 1);
	const char *dir = argv[1];
	char path[512];
	load(dir, "dtb.bin", dtb, sizeof dtb);
	load(dir, "initrd.bin", initrd, sizeof initrd);
	snprintf(path, sizeof path, "%s/cust.img", dir);
	cust = fopen(path, "rb");
	assert(cust);
	cust_blocks = 64 * 256;
	const uint32_t vers[] = { 0x50000000u, 0x70000000u };
	for (int i = 0; i < 2; i++) {		/* menu ask, default main, 5 s */
		uint32_t v = vers[i];
		assert(run(v, 0, 0, 0, 0, 0, 0) == GREEN);
		assert(last_block == 0xff101014u);	/* bar fully emptied */
		assert(run(v, 2000, 2200, 0, 0, 0, 0) == RED);
		assert(run(v, 0, 0, 0, 0, 2000, 2200) == WHITE);	/* Power boots main */
		assert(run(v, 3000, 3200, 2000, 2200, 0, 0) == RED);	/* Down, then Up */
		assert(run(v, 2000, 4000, 2000, 4000, 2000, 4000) == GREEN);	/* holds */
		assert(run(v, 0, 0, 0, 0, 0, 500) == GREEN);	/* down at start */
	}
	assert(run(0x30000000u, 0, 0, 0, 0, 0, 0) == YELLOW);
	assert(run(0x30000000u, 2000, 2200, 0, 0, 0, 0) == RED);
	assert(s2cr_read);

	/* healthy device: everything is found on a real ext4 image */
	const char *ok = "LUN0 OK CUST OK EXT4 OK CFG OK IMAGES OK";
	screen[0] = 0; wakes = 0;
	run(0x70000000u, 0, 0, 0, 0, 0, 0);
	has(ok); has("MODEL     Test Sky"); has("SPLASH    B8000000");
	has("SUM OK"); has("slot_suffix = \"_a\""); has("dtbo_idx = \"27\"");
	has("boot_a         LUN 4"); has("multiboot"); has("DTBS 12"); has("PAGE 00001000 DTB 00009107"); has("WORD D00DFEED"); has("ENTRIES 30");
	char sum[64], want[80] = {0};
	load(dir, "boot.sum", want, 16);
	snprintf(sum, sizeof sum, "SUM 1MB   %08X", (uint32_t)strtoul(want, 0, 10));
	has(sum);
	assert(!wakes && !cleared);
	if (argc > 2)
		fputs(screen, stdout);

	screen[0] = 0; mode = 0x22;		/* asleep: wake, then all good */
	run(0x70000000u, 0, 0, 0, 0, 0, 0);
	has("SENSE 2/0000"); has(ok);
	assert(wakes == 1 && mode == 0x11);

	screen[0] = 0; refuse = 2;		/* unit attention clears */
	run(0x70000000u, 0, 0, 0, 0, 0, 0);
	has(ok); assert(!refuse);

	screen[0] = 0; refuse = 1000;		/* never clears: carry on */
	assert(run(0x70000000u, 0, 0, 0, 0, 0, 0) == GREEN);
	has("CUST --"); refuse = 0;

	screen[0] = 0; sctlr = 1; reads = 0;	/* translating: hands off */
	run(0x70000000u, 0, 0, 0, 0, 0, 0);
	has("SMMU NOT DIRECT"); assert(!reads); sctlr = 0;

	screen[0] = 0; silent = 1; cleared = 0;	/* no answer: one timeout only */
	assert(run(0x70000000u, 0, 0, 0, 0, 0, 0) == GREEN);
	has("TIMEOUT"); assert(cleared == 1); silent = 0;

	/* T6: Volume Down loads cust and jumps with a correct ramdisk */
	static uint8_t dtb_copy[sizeof dtb], want_rd[0x8000], want_k[0x234000];
	memcpy(dtb_copy, dtb, sizeof dtb);
	load(dir, "kernel.bin", want_k, sizeof want_k);
	load(dir, "ramdisks.bin", want_rd, sizeof want_rd);
	screen[0] = 0; jumped = 0;
	run(0x70000000u, 0, 0, 0, 0, 0, 0);	/* no tap: main ROM */
	assert(!jumped && !win[0] && !memcmp(dtb, dtb_copy, sizeof dtb));
	has("VOLDN=NEXT"); has("MAIN ROM");
	screen[0] = 0;
	run(0x70000000u, 0, 0, 2000, 2200, 3000, 3200);
	if (argc > 2)
		fputs(screen, stdout);
	has("VS ABL    SAME");
	assert(jumped == 0xc0200000u);	/* skips the reserved 2 MB */
	assert(!memcmp(at(jumped, sizeof want_k), want_k, sizeof want_k));
	uint32_t n = 5000 + 4096;
	/* the ROM's own tree is passed on; ABL's is left alone */
	assert(jump_dtb >= WIN && !(jump_dtb & 7) && !memcmp(dtb, dtb_copy, sizeof dtb));
	const void *copy = ptr(jump_dtb);
	int chosen = fdt_path_offset(copy, "/chosen");
	assert(!strcmp(fdt_getprop(copy, chosen, "bootargs", 0),
		       "abl.args=1 main.only=1 rom.only=1 console=ttyMSM0"));
	uint32_t rd_at = (uint32_t)fdt64_ld(fdt_getprop(copy, chosen, "linux,initrd-start", 0));
	uint32_t end_at = (uint32_t)fdt64_ld(fdt_getprop(copy, chosen, "linux,initrd-end", 0));
	assert(rd_at && end_at > rd_at + n);
	assert(rd_at >= jumped + sizeof want_k);	/* ramdisk clear of the whole kernel */
	assert(!memcmp(at(rd_at, n), want_rd, n));
	const char *bc = (const char *)at(rd_at + n, end_at - rd_at - n);
	assert(!memcmp(at(end_at - 12, 12), "#BOOTCONFIG\n", 12));
	uint32_t blen, bsum, got_sum = 0;
	memcpy(&blen, at(end_at - 20, 4), 4);
	memcpy(&bsum, at(end_at - 16, 4), 4);
	assert(blen == end_at - 20 - rd_at - n);
	for (uint32_t i = 0; i < blen; i++)
		got_sum += (uint8_t)bc[i];
	assert(got_sum == bsum);
	assert(memmem(bc, blen, "androidboot.sky_loader=rom\n", 27));
	assert(memmem(bc, blen, "androidboot.sky_build=v0.14\n", 28));
	/* what the loader did, by name; ABL's values are not repeated */
	assert(memmem(bc, blen, "androidboot.sky_cmdline=\"rom.only=1 console=ttyMSM0\"\n", 52));
	assert(memmem(bc, blen, "androidboot.sky_bc_rom=", 23));
	assert(memmem(bc, blen, "androidboot.sky_bc_abl=", 23));
	assert(memmem(bc, blen, "androidboot.sky_bc_replaced=\"", 29));
	fwrite(bc, 1, blen, stderr);
	assert(memmem(bc, blen, "androidboot.sky_tree=own\n", 25));
	assert(memmem(bc, blen, "slot_suffix=_rom", 16));	/* the ROM's wins */
	assert(memmem(bc, blen, "androidboot.dtb_idx", 19));
	assert(memmem(bc, blen, "main_only", 9));	/* ABL's is kept whole */
	assert(!memmem(bc, blen, "init_fatal", 10));

	memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0; jumped = 0;
	run(0x70000000u, 3300, 90000, 2000, 2200, 3000, 3200);	/* after the choice Volume Up does nothing */
	assert(jumped == 0xc0200000u);

	screen[0] = 0; jumped = 0;		/* Volume Up first: main at once */
	run(0x70000000u, 2000, 2200, 3000, 3200, 0, 0);
	assert(!jumped);

	/* menu direct: no button needed; sums must match */
	for (int bad = 0; bad < 2; bad++) {
		snprintf(path, sizeof path, "%s/cust_%s.img", dir, bad ? "badsum" : "direct");
		fclose(cust); cust = fopen(path, "rb"); assert(cust);
		memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0; jumped = 0;
		run(0x70000000u, 0, 0, 0, 0, 0, 0);
		has("DIRECT: rom");
		if (bad) {
			has("WRONG"); has("SUM DOES NOT MATCH");
			assert(!jumped);
			logged(dtb_copy, "androidboot.sky_log=SUM_DOES_NOT_MATCH_bootcfg\n");
			has("REASON SAVED");
			/* ABL's bootconfig unusable: say so, leave the device tree alone */
			static uint32_t keep[sizeof initrd / 4];
			memcpy(keep, initrd, sizeof initrd);
			const uint8_t *end = (const uint8_t *)initrd + 5000 + 4096;
			uint32_t sz = sizeof initrd;
			while (sz && memcmp((const uint8_t *)initrd + sz - 12, "#BOOTCONFIG\n", 12))
				sz--;
			end = (const uint8_t *)initrd + sz;
			((uint8_t *)initrd)[sz - 2] = '?';
			memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0;
			run(0x70000000u, 0, 0, 0, 0, 0, 0);
			has("REASON NOT SAVED: NO BOOTCONFIG AT INITRD END");
			assert(!jumped && !memcmp(dtb, dtb_copy, sizeof dtb));
			memcpy(initrd, keep, sizeof initrd);
			le32_put((uint8_t *)end - 20, 0x7800);
			memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0;
			run(0x70000000u, 0, 0, 0, 0, 0, 0);
			has("REASON NOT SAVED: BOOTCONFIG TOO BIG");
			assert(!jumped && !memcmp(dtb, dtb_copy, sizeof dtb));
			memcpy(initrd, keep, sizeof initrd);
		} else {
			has("MATCHES boot.cfg"); assert(jumped == 0xc0200000u && !strstr(screen, "WRONG"));
		}
	}
	memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0; jumped = 0;
	run(0x70000000u, 2000, 2200, 0, 0, 0, 0);	/* Volume Up: main ROM */
	assert(!jumped);
	/* entries with their own tree */
	{
		snprintf(path, sizeof path, "%s/cust_own.img", dir);
		fclose(cust); cust = fopen(path, "rb"); assert(cust);
		memcpy(dtb, dtb_copy, sizeof dtb); memset(win, 0, sizeof win);
		screen[0] = 0; jumped = jump_dtb = 0;
		run(0x70000000u, 0, 0, 0, 0, 0, 0);
		if (argc > 2)
			fputs(screen, stdout);
		assert(jumped == 0xc0200000u && jump_dtb >= WIN && !(jump_dtb & 7));
		assert(!memcmp(dtb, dtb_copy, sizeof dtb));	/* ABL's tree untouched */
		has("ENTRY'S OWN DEVICE TREE");
		const void *t = ptr(jump_dtb);
		assert(!fdt_check_header(t) && fdt_totalsize(t) <= DT_MAX);
		int node = fdt_path_offset(t, "/chosen"), len;
		assert(!strcmp(fdt_getprop(t, node, "bootargs", 0),
			       "abl.args=1 main.only=1 rom.only=1 console=ttyMSM0"));
		uint64_t from = fdt64_ld(fdt_getprop(t, node, "linux,initrd-start", 0));
		uint64_t to = fdt64_ld(fdt_getprop(t, node, "linux,initrd-end", &len));
		assert(len == 8 && from >= WIN && to > from);
		assert(!memcmp(at(from, n), want_rd, n));
		assert(!memcmp(at(to - 12, 12), "#BOOTCONFIG\n", 12));
		const char *b = (const char *)at(from + n, to - from - n);
		uint32_t blen2 = le32(to - 20);
		assert(blen2 == to - 20 - from - n);
		assert(memmem(b, blen2, "androidboot.sky_loader=rom\n", 27));
		assert(memmem(b, blen2, "androidboot.sky_tree=own\n", 25));
		assert(memmem(b, blen2, "androidboot.hardware=qcom\n", 26));
		assert(memmem(b, blen2, "slot_suffix=_rom", 16));	/* the ROM's wins */
		assert(!memmem(b, blen2, "slot_suffix = ", 14));
		assert(memmem(b, blen2, "androidboot.dtb_idx", 19));	/* ABL's others stay */
		assert(!memmem(b, blen2, "init_fatal", 10));
		assert(strcmp(fdt_getprop(t, 0, "model", 0), "ROM"));	/* ABL's */
		assert(memmem(b, blen2, "main_only", 9));
	}
	static const char *const refused[][2] = {
		{ "own_missing", "DTB FILE NOT FOUND" },
		{ "own_raw", "DTB NOT MADE BY SKYTOOL" },
		{ "own_nores", "NOT RESERVED IN ROM TREE: 00000000C0000000" },
		{ "own_junk", "DTB FILE BAD" },
		{ "own_odd", "DTB FILE BAD" },
		{ "own_nosum", "NEEDS sum_dtb AND sum_drop" },
		{ "own_badsum", "SUM OF DTB DOES NOT MATCH" },
		{ "nodtb", "ENTRY NEEDS dtb AND drop" },
		{ "nodrop", "ENTRY NEEDS dtb AND drop" },
		{ "baddrop", "SUM OF DROP LIST DOES NOT MATCH" },
	};
	for (unsigned i = 0; i < sizeof refused / sizeof refused[0]; i++) {
		snprintf(path, sizeof path, "%s/cust_%s.img", dir, refused[i][0]);
		fclose(cust); cust = fopen(path, "rb"); assert(cust);
		memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0; jumped = 0;
		run(0x70000000u, 0, 0, 0, 0, 0, 0);
		has(refused[i][1]);
		assert(!jumped);
	}
	snprintf(path, sizeof path, "%s/cust.img", dir);
	fclose(cust); cust = fopen(path, "rb"); assert(cust);

	dtb[0] = 0; screen[0] = 0;		/* bad device tree pointer data */
	run(0x70000000u, 0, 0, 0, 0, 0, 0);
	has("DT        NOT FOUND"); has(ok);

	/* boot once: the note counts only between its two times, without a menu or countdown */
	memcpy(dtb, dtb_copy, sizeof dtb);
	static const struct { uint32_t at; const char *img; int boots; } once[] = {
		{ 1000, "cust_once", 1 }, { 1060, "cust_once", 1 }, { 999, "cust_once", 0 }, { 1061, "cust_once", 0 },
		{ 0, "cust_once", 0 }, { 0xffffffffu, "cust_once", 0 }, { 1030, "cust_once_long", 0 },
		{ 1030, "cust_once_name", 0 }, { 1030, "cust_once_junk", 0 }, { 1030, "cust_once_big", 0 },
	};
	for (unsigned i = 0; i < sizeof once / sizeof *once; i++)
		for (int k = 0; k < 2; k++) {
			snprintf(path, sizeof path, "%s/%s.img", dir, once[i].img);
			fclose(cust); cust = fopen(path, "rb"); assert(cust);
			memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0; jumped = 0; rtc = once[i].at;
			run(vers[k], 0, 0, 0, 0, 0, 0);
			has("ONCE  ");
			if (!!jumped != once[i].boots) {
				fprintf(stderr, "%s at %u: %d\n%s", once[i].img, rtc, !!jumped, screen);
				assert(0);
			}
			assert(once[i].boots ? t < 5000 : t > 5000);	/* 3 s of it to read the log. Else the normal menu, and the main ROM */
			rtc = once[i].at;
			jumped = 0;
			run(vers[k], 0, 90000, 0, 0, 0, 0);	/* Volume Up held: main ROM */
			assert(!jumped);
		}

	/* Volume Up held must give the main ROM even if a ROM is the default */
	snprintf(path, sizeof path, "%s/cust_once_direct.img", dir);
	fclose(cust); cust = fopen(path, "rb"); assert(cust);
	memcpy(dtb, dtb_copy, sizeof dtb); screen[0] = 0; jumped = 0; rtc = 1030;
	run(0x70000000u, 0, 90000, 0, 0, 0, 0);
	has("DEFAULT rom"); assert(!jumped && t < 2000);

	puts("stub: ok");

	return 0;
}
#endif
