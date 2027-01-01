/*
 * The loader, run before the stock kernel with the MMU off: checks the boot
 * data and storage (read only), reads boot.cfg and the ROMs on cust,
 * shows the menu, and starts the ROM that was picked or the stock kernel.
 * What depends on the phone is in devices/NAME/loader.h. Power and Volume Down: PMIC PON real-time status,
 * read through the SPMI arbiter's observer (read-only) channel. Register layout
 * follows Linux drivers/spmi/spmi-pmic-arb.c (GPL-2.0).
 * Writes outside the framebuffer: the arbiter's read command, and for storage
 * our own buffers, one request slot and the doorbell (or clear on timeout).
 * The only storage command that changes anything is START STOP UNIT (power
 * state). Nothing is ever written to flash.
 */
#include <stdint.h>
#include "font8x16.h"
#include "merge.h"

#ifndef HOST_TEST
static inline uint32_t rd32(uint64_t a) { return *(volatile uint32_t *)a; }
static inline void wr32(uint64_t a, uint32_t v) { *(volatile uint32_t *)a = v; }
static inline uint64_t rd64(uint64_t a) { return *(volatile uint64_t *)a; }
static inline void wr64(uint64_t a, uint64_t v) { *(volatile uint64_t *)a = v; }
static inline void wr8(uint64_t a, uint32_t v) { *(volatile uint8_t *)a = (uint8_t)v; }
/* Start a kernel as the arm64 boot protocol asks: x0 = device tree, x1-x3 = 0. */
static inline void enter_kernel(uint64_t kernel, uint64_t fdt)
{
	register uint64_t x0 __asm__("x0") = fdt;
	__asm__ volatile("dsb sy; ic iallu; dsb sy; isb; mov x1, xzr; mov x2, xzr; mov x3, xzr; br %1"
			 :: "r"(x0), "r"(kernel) : "x1", "x2", "x3", "memory");
}
static inline uint64_t ticks(void)
{
	uint64_t t;
	__asm__ volatile("isb; mrs %0, cntpct_el0" : "=r"(t));
	return t;
}
static inline uint64_t tick_hz(void)
{
	uint64_t f;
	__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(f));
	return f;
}
static inline void cache_flush(uint64_t a)
{
	__asm__ volatile("dc civac, %0" :: "r"(a) : "memory");
}
static inline void barrier(void) { __asm__ volatile("dsb sy" ::: "memory"); }
/* Bytes in the smallest data cache line of any CPU. */
static inline uint32_t cache_line(void)
{
	uint64_t v;
	__asm__ volatile("mrs %0, ctr_el0" : "=r"(v));
	return 4u << ((v >> 16) & 15);
}
/* n is a multiple of 64, both addresses of 8. With the MMU off every access goes to RAM: use few, large ones. */
static inline void copy_fast(uint64_t to, uint64_t from, uint32_t n)
{
	uint64_t a, b, c, d;
	for (; n; n -= 64)
		__asm__ volatile("ldp %2, %3, [%1], #16; ldp %4, %5, [%1], #16; stp %2, %3, [%0], #16; stp %4, %5, [%0], #16;"
				 "ldp %2, %3, [%1], #16; ldp %4, %5, [%1], #16; stp %2, %3, [%0], #16; stp %4, %5, [%0], #16"
				 : "+r"(to), "+r"(from), "=&r"(a), "=&r"(b), "=&r"(c), "=&r"(d) :: "memory");
}
extern char _stack_top[];
static inline uint64_t dma_base(void) { return (uint64_t)(uintptr_t)_stack_top; }
static inline void *mem(uint64_t a) { return (void *)(uintptr_t)a; }
static inline void *ptr(uint64_t a) { return (void *)(uintptr_t)a; }
static inline uint32_t cur_el(void)
{
	uint64_t v;
	__asm__ volatile("mrs %0, CurrentEL" : "=r"(v));
	return (v >> 2) & 3;
}
static inline void screen_log(const char *s) { (void)s; }
/*
 * The bootloader leaves the instruction cache off, so each instruction of our loops is fetched from RAM.
 * It may be on with the MMU off, and the arm64 boot protocol lets a kernel start either way; still, what
 * was there is put back before any kernel runs. Returns the old register.
 */
static inline uint64_t icache_on(void)
{
	uint64_t v = 0;
	if (cur_el() != 1)
		return 0;
	__asm__ volatile("mrs %0, sctlr_el1" : "=r"(v));
	__asm__ volatile("dsb sy; ic iallu; dsb sy; isb; msr sctlr_el1, %0; isb" :: "r"(v | 1u << 12) : "memory");
	return v;
}
static inline void icache_back(uint64_t old)
{
	if (cur_el() == 1)
		__asm__ volatile("dsb sy; msr sctlr_el1, %0; isb; ic iallu; dsb sy; isb" :: "r"(old) : "memory");
}

#endif

#include "cfg.c"

#define BUILD		"v0.14"	/* the same as versionName in app/build.gradle.kts */
#include "device.h"
#define NO_IDX		0xffffffffu
#define DT_MAX		0x200000u	/* largest DTB or overlay */
#define DT_AREA		(4u * DT_MAX)	/* DTB, overlay, scratch (twice as large) */
#define DROP_MAX	0x8000u	/* the main ROM list */
#define BAND_PIXELS	(1080 * 200)
#define SCREEN_END	2340
#define SECONDS		20
/* countdown bar under the band: one block disappears each second */
#define BAR_TOP		484
#define BAR_ROWS	12
#define BLOCK_W		(960 / SECONDS)
#define BLACK		0xff101014u	/* screen background */
#ifdef USERDEBUG
#define TEXT_TOP	1020		/* error details, only shown on a failure */
#else
#define TEXT_TOP	540		/* under the header, boot choice and bar */
#define UI_HINT		2290
#endif
#define SCALE		2
#define COLS		64
#ifdef USERDEBUG
#define PANEL_X		64	/* lines up with the card labels */
#define PANEL_COLS	60
#else
#define PANEL_X		28
#define PANEL_COLS	COLS
#endif
#define LINE_H		(16 * SCALE)
#ifdef USERDEBUG
#define LINES		((1950 - TEXT_TOP) / LINE_H)
#define UI_HINT		2140
#else
#define LINES		((2250 - TEXT_TOP) / LINE_H)
#endif
#define GREEN	0xff6ee7a0u
#define YELLOW	0xffffd166u	/* PMIC could not be read */
#define RED	0xffff7a85u
#define BLUE	0xff6ea8ffu
#define WHITE	0xfff4f4f8u

#define SLOT		31
#define BLOCK		4096
#ifndef USERDEBUG
#define DIAG				/* measurements and comparisons that only fill the log: they cost time */
#endif
#define CHUNK		16		/* blocks per large read */
/* Our memory after the stack. skytool patch-boot reserves it (STACK). */
#define B_UCD		0x00000
#define B_DATA		0x01000		/* CHUNK blocks */
#define B_GD		0x11000
#define B_INODE		0x12000
#define B_EXT		0x13000
#define B_DIR		0x14000
#define B_FILE		0x15000
#define B_ROOT		0x16000
#define B_TEXT		0x17000
#define B_CFG		0x18000
#define B_LOG		0x1a000		/* userdebug: LOG_LINES lines kept for errors */
#define LOG_LINES	64
#define B_SIZE		0x1c000

void stub_main(uint64_t fdt);


/* Clear the whole panel where the layout does not cover it. */
#ifdef PANEL_PIXELS
static void wipe(void)
{
	for (uint32_t i = 0; i < PANEL_PIXELS; i++)
		wr32(PANEL_BASE + 4UL * i, 0xff101014u);
}
#else
#define wipe() do { } while (0)
#endif

#include "ui.h"
#ifdef USERDEBUG
#define UI(call)	call
#define DBG(call)	do { } while (0)
#else
#define UI(call)	do { } while (0)
#define DBG(call)	call
#endif

static void paint(uint32_t colour)
{
#ifdef USERDEBUG
	(void)colour;		/* no status band */
	return;
#else
	/* a small light at the top shows the last button */
	ui_rect(0, 0, 1080, 200, BLACK);
	ui_box(480, 150, 120, 20, 10, colour);
#endif
}

static void clear_screen(void)
{
#ifdef USERDEBUG
	return;			/* ui_open() draws the screen */
#endif
#ifdef PANEL_PIXELS
	wipe();
#else
	for (uint32_t i = 1080 * 200; i < 1080 * SCREEN_END; i++)
		wr32(FB_BASE + 4UL * i, BLACK);
#endif
}

static void block(uint32_t n, uint32_t colour)
{
#ifdef USERDEBUG
	/* one thin countdown bar above the status line */
	ui_rect(60 + n * 48, 2044, 48, 8, colour == BLACK ? UI_EDGE : UI_TEST);
	return;
#endif
	for (uint32_t y = BAR_TOP; y < BAR_TOP + BAR_ROWS; y++)
		for (uint32_t x = 60 + n * BLOCK_W; x < 60 + (n + 1) * BLOCK_W - 6; x++)
			wr32(PIXEL(x, y), colour);
}

/* Draw one line in the log panel, padded so it overwrites the old line. */
static void draw_line(uint32_t line, const char *str)
{
	uint32_t ink = ui_ink(str);

	for (uint32_t col = 0; col < PANEL_COLS; col++) {
		unsigned char c = *str ? (unsigned char)*str++ : ' ';
		if (c < 0x20 || c > 0x7e)
			c = '?';
		for (uint32_t y = 0; y < LINE_H; y++)
			for (uint32_t x = 0; x < 8 * SCALE; x++) {
				int on = font8x16[c - 0x20][y / SCALE] & (0x80 >> (x / SCALE));
				uint32_t py = TEXT_TOP + line * LINE_H + y;
				uint32_t px = PANEL_X + col * 8 * SCALE + x;
				wr32(PIXEL(px, py), on ? ink : UI_CARD);
			}
	}
}

#ifdef USERDEBUG
/* No .bss: the kept lines live in our buffer memory. */
static char *log_line(uint32_t line)
{
	return (char *)mem(((dma_base() + 0xfff) & ~0xfffULL) + B_LOG) + line * (COLS + 1);
}

static void log_clear(void)
{
	for (uint32_t i = 0; i < LOG_LINES; i++)
		*(volatile char *)log_line(i) = 0;
}

/* Something failed: what was selected, why, and only the lines that show an error. */
static void log_show(const char *title, const char *selected, const char *why)
{
	uint16_t pick[LOG_LINES];
	uint32_t n = 0;

	for (uint32_t i = 0; i < LOG_LINES; i++) {
		const char *s = log_line(i);
		if (!*s || !ui_is_error(s))
			continue;
		uint32_t k = 0;
		while (why[k] && s[k] == why[k])
			k++;
		if (!why[k] && !s[k])	/* the reason is already on the screen */
			continue;
		/* an indented line needs the file name above it */
		if (i && s[0] == ' ' && (!n || pick[n - 1] != i - 1))
			pick[n++] = (uint16_t)(i - 1);
		if (n < LOG_LINES)
			pick[n++] = (uint16_t)i;
	}

	ui_open(title);
	ui_box(16, 420, 1048, 180, 32, UI_CARD);
	ui_text(64, 452, "SELECTED", 2, UI_MUTED, UI_CARD);
	ui_text(64, 504, selected, 4, UI_TEST, UI_CARD);
	uint32_t len = 0;
	while (why[len])
		len++;
	ui_box(16, 640, 1048, len > 28 ? 256 : 176, 32, UI_CARD);
	ui_text(64, 672, "ERROR", 2, UI_MUTED, UI_CARD);
	ui_wrap(64, 724, why, UI_BAD);
	if (!n)
		return;
	uint32_t from = n > LINES ? n - LINES : 0;
	ui_box(16, TEXT_TOP - 100, 1048, (n - from) * LINE_H + 132, 32, UI_CARD);
	ui_text(64, TEXT_TOP - 68, "DETAILS", 2, UI_MUTED, UI_CARD);
	for (uint32_t i = from; i < n; i++)
		draw_line(i - from, log_line(pick[i]));
}
#endif

static void text(uint32_t line, const char *str)
{
	screen_log(str);
#ifdef USERDEBUG
	if (line < LOG_LINES) {		/* kept, not shown */
		volatile char *to = log_line(line);
		uint32_t i = 0;
		for (; i < COLS && str[i]; i++)
			to[i] = str[i];
		to[i] = 0;
	}
#else
	if (line < LINES)
		draw_line(line, str);
#endif
}

/* A line being built. */
struct ln { char b[COLS + 1]; int n; };

static void c_(struct ln *l, char c)
{
	if (l->n < COLS)
		l->b[l->n++] = c;
	l->b[l->n] = 0;
}
static void s_(struct ln *l, const char *s)
{
	while (*s)
		c_(l, *s++);
}
static void h_(struct ln *l, uint32_t v, int digits)
{
	for (int i = 4 * (digits - 1); i >= 0; i -= 4)
		c_(l, "0123456789ABCDEF"[(v >> i) & 15]);
}
static void x_(struct ln *l, const char *label, uint32_t v)
{
	s_(l, label);
	h_(l, v, 8);
}
static void d_(struct ln *l, uint64_t v)
{
	char t[21];
	int n = 0;
	do {
		t[n++] = (char)('0' + v % 10);
		v /= 10;
	} while (v);
	while (n)
		c_(l, t[--n]);
}
static void start(struct ln *l, const char *s)
{
	l->n = 0;
	l->b[0] = 0;
	s_(l, s);
}

struct fs { uint32_t first, blocks, ipg, isize, dsize; };

#define MAX_RAM		8
#define MAX_RESV	96
struct range { uint64_t from, to; };
/* What the device tree says about memory and where its initrd values are. */
struct boot_info {
	uint64_t fdt, fdt_size, initrd, initrd_end, start_at, end_at;
	uint32_t start_len, end_len, nram, nresv;
	uint32_t dtb_idx, dtbo_idx;	/* what ABL picked; NO_IDX if not told */
	int full;			/* a list overflowed: do not place anything */
	struct range ram[MAX_RAM], resv[MAX_RESV];
};

/* Screen position and storage state. On the stack: the stub has no .bss. */
struct ctx {
	uint64_t hz, slot, buf;
	uint32_t line, sense;
	int dead;			/* a command timed out: stop storage */
	uint64_t sctlr;			/* as the bootloader left it */
	uint64_t logo;			/* copy of the picture the bootloader left, or 0 */
	struct fs fs;			/* cust, once mounted */
	const struct cfg *cfg;		/* boot.cfg, if it parsed */
	const struct entry *pick;	/* the files entry to boot */
};

/* Print at the next line. */
static void out(struct ctx *c, struct ln *l) { text(c->line++, l->b); }
static void say(struct ctx *c, const char *s) { text(c->line++, s); }
/* Shown before something that could hang; the next out() replaces it. */
static void trying(struct ctx *c, const char *s) { text(c->line, s); }

/* All reads of buffers and the device tree are aligned 32 bit ones. */
static uint32_t rd8(uint64_t a) { return (rd32(a & ~3ULL) >> (8 * (a & 3))) & 0xff; }
static uint32_t le16(uint64_t a) { return rd8(a) | rd8(a + 1) << 8; }
static uint32_t le32(uint64_t a) { return le16(a) | le16(a + 2) << 16; }
static uint32_t swap32(uint32_t v)
{
	return v >> 24 | ((v >> 8) & 0xff00) | ((v << 8) & 0xff0000) | v << 24;
}
static uint32_t be32(uint64_t a) { return swap32(le32(a)); }
/* 4 bytes at any address, with two aligned reads at most */
static uint32_t le32_fast(uint64_t a)
{
	uint32_t shift = 8 * (a & 3);
	uint32_t v = rd32(a & ~3ULL) >> shift;
	if (shift)
		v |= rd32((a & ~3ULL) + 4) << (32 - shift);
	return v;
}

static int starts(uint64_t a, const char *s)
{
	while (*s)
		if (rd8(a++) != (unsigned char)*s++)
			return 0;
	return 1;
}

static void pause_for(uint64_t n)
{
	uint64_t until = ticks() + n;
	while (ticks() < until)
		;
}

/* ---- boot data: CPU state, device tree, bootconfig ---- */

#define DT_MAGIC	0xd00dfeedu

static int in_ram(uint64_t a) { return a >= 0x80000000ULL && a < 0x900000000ULL; }

static uint64_t dt_num(uint64_t p, uint32_t len)
{
	return len >= 8 ? (uint64_t)be32(p) << 32 | be32(p + 4) : be32(p);
}


static int contains(uint64_t a, const char *s)
{
	for (int i = 0; i < 64 && rd8(a); i++, a++)
		if (starts(a, s))
			return 1;
	return 0;
}

static void add_range(struct range *r, uint32_t *n, uint32_t max, uint64_t from, uint64_t len,
		      int *full)
{
	if (!len)
		return;
	if (*n == max) {
		*full = 1;
		return;
	}
	r[*n].from = from;
	r[(*n)++].to = from + len;
}

static void dt_info(struct ctx *c, uint64_t fdt, struct boot_info *bi)
{
	struct ln l;
	uint64_t node[2] = { 0, 0 };	/* names of the nodes at depth 1 and 2 */

	bi->initrd = bi->initrd_end = bi->start_at = bi->end_at = 0;
	bi->fdt = bi->fdt_size = 0;
	bi->start_len = bi->end_len = bi->nram = bi->nresv = 0;
	bi->full = 0;
	bi->dtb_idx = bi->dtbo_idx = NO_IDX;
	trying(c, "DT ...");
	if (!in_ram(fdt) || (fdt & 7) || be32(fdt) != DT_MAGIC) {
		say(c, "DT        NOT FOUND AT X0");
		return;
	}
	uint32_t size = be32(fdt + 4);
	uint64_t p = fdt + be32(fdt + 8), strings = fdt + be32(fdt + 12);
	uint64_t end = fdt + (size < 0x400000 ? size : 0x400000);
	start(&l, "");
	x_(&l, "DT SIZE   ", size);
	out(c, &l);
	bi->fdt = fdt;
	bi->fdt_size = size;
	/* the reserve map: pairs of address and size, ended by zeros */
	for (uint64_t r = fdt + be32(fdt + 16); r + 16 <= end; r += 16) {
		uint64_t a = dt_num(r, 8), n = dt_num(r + 8, 8);
		if (!a && !n)
			break;
		add_range(bi->resv, &bi->nresv, MAX_RESV, a, n, &bi->full);
	}
	int depth = 0;
	while (p < end) {
		uint32_t tok = be32(p);
		p += 4;
		if (tok == 1) {			/* begin node */
			if (depth == 1 || depth == 2)
				node[depth - 1] = p;
			depth++;
			while (p < end && rd8(p))
				p++;
			p = (p + 4) & ~3ULL;
		} else if (tok == 2) {
			depth--;
		} else if (tok == 3) {
			uint32_t len = be32(p);
			uint64_t name = strings + be32(p + 4), v = p + 8;
			p = (v + len + 3) & ~3ULL;
			if (depth == 1 && starts(name, "model")) {
				start(&l, "MODEL     ");
				for (uint32_t i = 0; i < len && rd8(v + i); i++)
					c_(&l, (char)rd8(v + i));
				out(c, &l);
			} else if (depth == 2 && starts(node[0], "chosen")) {
				if (starts(name, "linux,initrd-start")) {
					bi->initrd = dt_num(v, len);
					bi->start_at = v;
					bi->start_len = len;
				}
				if (starts(name, "linux,initrd-end")) {
					bi->initrd_end = dt_num(v, len);
					bi->end_at = v;
					bi->end_len = len;
				}
			} else if (depth == 2 && (starts(node[0], "memory@") ||
				   (starts(node[0], "memory") && !rd8(node[0] + 6))) &&
				   starts(name, "reg")) {
				for (uint32_t i = 0; i + 16 <= len; i += 16)
					add_range(bi->ram, &bi->nram, MAX_RAM, dt_num(v + i, 8),
						  dt_num(v + i + 8, 8), &bi->full);
				for (uint32_t i = 0; i + 16 <= len && i < 16 * 4; i += 16) {
					start(&l, "RAM       ");
					x_(&l, "", be32(v + i));
					x_(&l, "", be32(v + i + 4));
					x_(&l, " LEN ", be32(v + i + 8));
					x_(&l, "", be32(v + i + 12));
					out(c, &l);
				}
			} else if (depth == 3 && starts(node[0], "reserved-memory") &&
				   starts(name, "reg") && len >= 16) {
				for (uint32_t i = 0; i + 16 <= len; i += 16)
					add_range(bi->resv, &bi->nresv, MAX_RESV, dt_num(v + i, 8),
						  dt_num(v + i + 8, 8), &bi->full);
				if (!contains(node[1], "splash"))
					continue;
				start(&l, "");
				x_(&l, "SPLASH    ", (uint32_t)dt_num(v, 8));
				x_(&l, " LEN ", (uint32_t)dt_num(v + 8, 8));
				out(c, &l);
			}
		} else if (tok != 4) {
			break;
		}
	}
}

#ifndef CMDLINE_ONLY
/* Show the value of one bootconfig key: key = "value" */
static void bc_key(struct ctx *c, uint64_t p, uint32_t size, const char *key)
{
	struct ln l;
	uint32_t klen = 0;
	while (key[klen])
		klen++;
	for (uint32_t i = 0; i + klen < size; i++) {
		if ((i && rd8(p + i - 1) != '\n') || !starts(p + i, key))
			continue;
		start(&l, "  ");
		for (uint32_t j = i + 12; j < size && rd8(p + j) && rd8(p + j) != '\n'; j++)
			c_(&l, (char)rd8(p + j));	/* skips "androidboot." */
		out(c, &l);
		return;
	}
	start(&l, "  NO ");
	s_(&l, key + 12);
	out(c, &l);
}

/* The number after a bootconfig key, quoted or not, or NO_IDX. */
static uint32_t bc_num(uint64_t p, uint32_t size, const char *key)
{
	uint32_t klen = 0;

	while (key[klen])
		klen++;
	for (uint32_t i = 0; i + klen < size; i++) {
		if ((i && rd8(p + i - 1) != '\n' && rd8(p + i - 1)) || !starts(p + i, key))
			continue;
		uint32_t j = i + klen, v = 0, digits = 0;
		while (j < size && (rd8(p + j) == ' ' || rd8(p + j) == '=' || rd8(p + j) == '"'))
			j++;
		for (; j < size && rd8(p + j) >= '0' && rd8(p + j) <= '9' && digits < 4; j++, digits++)
			v = v * 10 + rd8(p + j) - '0';
		return digits ? v : NO_IDX;
	}
	return NO_IDX;
}

static void bootconfig(struct ctx *c, struct boot_info *bi)
{
	struct ln l;
	uint64_t e = bi->initrd_end;

	start(&l, "");
	x_(&l, "INITRD    ", (uint32_t)bi->initrd);
	x_(&l, " END ", (uint32_t)e);
	out(c, &l);
	if (!in_ram(bi->initrd) || !in_ram(e) || e - bi->initrd < 32 ||
	    !starts(e - 12, "#BOOTCONFIG\n")) {
		say(c, "BOOTCONF  NOT FOUND AT INITRD END");
		return;
	}
	uint32_t size = le32(e - 20), want = le32(e - 16), sum = 0;
	if (size > 0x8000 || size + 20 > e - bi->initrd) {
		say(c, "BOOTCONF  BAD SIZE");
		return;
	}
	uint64_t p = e - 20 - size;
	for (uint32_t i = 0; i < size; i++)
		sum += rd8(p + i);
	start(&l, "BOOTCONF  SIZE ");
	d_(&l, size);
	s_(&l, sum == want ? " SUM OK" : " SUM BAD");
	out(c, &l);
	bc_key(c, p, size, "androidboot.slot_suffix");
	bc_key(c, p, size, "androidboot.dtb_idx");
	bc_key(c, p, size, "androidboot.dtbo_idx");
	bc_key(c, p, size, "androidboot.verifiedbootstate");
	bi->dtb_idx = bc_num(p, size, "androidboot.dtb_idx");
	bi->dtbo_idx = bc_num(p, size, "androidboot.dtbo_idx");
}
#else
/* Did ABL ask for Android, not recovery or fastbootd? Those use the same kernel. */
static int normal_boot(const struct boot_info *bi)
{
	static const char want[] = "androidboot.force_normal_boot=1";
	int len = 0, node = bi->fdt ? fdt_path_offset(ptr(bi->fdt), "/chosen") : -1;
	const char *args = node < 0 ? 0 : fdt_getprop(ptr(bi->fdt), node, "bootargs", &len);
	int n = sizeof(want) - 1;

	for (int i = 0; args && i + n < len; i++)
		if ((!i || args[i - 1] == ' ') && !memcmp(args + i, want, n) &&
		    (!args[i + n] || args[i + n] == ' '))
			return 1;
	return 0;
}
#endif

/* ---- storage commands ---- */

static void flush(uint64_t a, uint32_t len)
{
	uint32_t line = cache_line();

	for (uint64_t p = a & ~(uint64_t)(line - 1); p < a + len; p += line)
		cache_flush(p);
	barrier();
}

static void clear_command(struct ctx *c)
{
	for (uint32_t i = 0; i < BLOCK; i += 4)
		wr32(c->buf + B_UCD + i, 0);
}

/*
 * Send the command built in the UCD through the request list the bootloader
 * left running. Returns -1 (no answer) or transfer status << 8 | SCSI status.
 */
static int submit(struct ctx *c, uint32_t bytes, uint64_t data)
{
	uint64_t ucd = c->buf + B_UCD, slot = c->slot;

	if (c->dead)
		return -1;
	if (bytes) {
		wr32(ucd + 1024, (uint32_t)data);	/* one PRDT entry */
		wr32(ucd + 1028, (uint32_t)(data >> 32));
		wr32(ucd + 1036, bytes - 1);
		flush(data, bytes);
	}
	wr32(slot + 0, bytes ? 0x15000000 : 0x11000000);
	wr32(slot + 4, 0);
	wr32(slot + 8, 0x0f);				/* status: not done */
	wr32(slot + 12, 0);
	wr32(slot + 16, (uint32_t)ucd);
	wr32(slot + 20, (uint32_t)(ucd >> 32));
	wr32(slot + 24, 128 | 128 << 16);		/* response size, offset */
	wr32(slot + 28, (bytes ? 1 : 0) | 256 << 16);	/* PRDT count, offset */
	flush(ucd, BLOCK);
	flush(slot, 32);

	wr32(UFS_BASE + 0x58, 1u << SLOT);
	uint64_t end = ticks() + 2 * c->hz;
	while (rd32(UFS_BASE + 0x58) & (1u << SLOT))
		if (ticks() >= end) {
			/* cancel, so nothing lands in memory once Linux runs */
			wr32(UFS_BASE + 0x5c, ~(1u << SLOT));
			c->dead = 1;
			return -1;
		}
	flush(ucd, BLOCK);
	flush(slot, 32);
	if (bytes)
		flush(data, bytes);

	uint32_t ocs = rd32(slot + 8) & 0xf;
	return (int)(ocs << 8 | rd32(ucd + 512 + 4) >> 24);
}

/*
 * One SCSI command; w0 and w1 are CDB bytes 0-7, w2 bytes 8-11. CHECK
 * CONDITION is retried; the last sense is kept as key << 16 | ASC << 8 | ASCQ.
 */
static int scsi(struct ctx *c, uint32_t lun, uint32_t w0, uint32_t w1, uint32_t w2,
		uint32_t bytes, uint64_t data, int tries)
{
	uint64_t ucd = c->buf + B_UCD;
	int r = 0;

	c->sense = 0;
	while (tries--) {
		clear_command(c);
		wr32(ucd + 0, 0x01 | (bytes ? 0x40 : 0) << 8 | lun << 16 | SLOT << 24);
		wr32(ucd + 12, swap32(bytes));
		wr32(ucd + 16, w0);
		wr32(ucd + 20, w1);
		wr32(ucd + 24, w2);
		r = submit(c, bytes, data);
		if (r != 2)
			break;
		/* sense data starts at byte 34 of the response */
		uint64_t s = ucd + 512 + 34;
		c->sense = (rd8(s + 2) & 0xf) << 16 | rd8(s + 12) << 8 | rd8(s + 13);
		if (tries)
			pause_for(c->hz / 20);
	}
	return r;
}

/* READ(10) of n blocks. */
static int read10(struct ctx *c, uint32_t lun, uint32_t lba, uint32_t n, uint64_t data)
{
	return scsi(c, lun, 0x28 | (lba >> 24) << 16 | ((lba >> 16) & 0xff) << 24,
		    ((lba >> 8) & 0xff) | (lba & 0xff) << 8 | (n >> 8) << 24,
		    n & 0xff, n * BLOCK, data, 8);
}

/* Read-only query: 3 = read attribute, 5 = read flag. -1 if refused. */
static int query(struct ctx *c, uint32_t opcode, uint32_t idn)
{
	uint64_t ucd = c->buf + B_UCD;

	clear_command(c);
	wr32(ucd + 0, 0x16 | SLOT << 24);		/* query request */
	wr32(ucd + 4, 0x01 << 8);			/* standard read */
	wr32(ucd + 12, opcode | idn << 8);
	int r = submit(c, 0, 0);
	uint32_t head = rd32(ucd + 512), code = rd32(ucd + 512 + 4);
	if (r < 0 || r >> 8 || (head & 0xff) != 0x36 || ((code >> 16) & 0xff))
		return -1;
	return (int)(be32(ucd + 512 + 20) & 0xff);
}

/* "label OK" or "label status xx sense k/aaqq" */
static void result(struct ctx *c, struct ln *l, int r)
{
	if (!r) {
		s_(l, " OK");
	} else if (r < 0) {
		s_(l, " NO ANSWER");
	} else {
		s_(l, " ST ");
		h_(l, (uint32_t)r, 4);
		if (r == 2) {
			s_(l, " SENSE ");
			h_(l, c->sense >> 16, 1);
			c_(l, '/');
			h_(l, c->sense, 4);
		}
	}
}

static void power_line(struct ctx *c, const char *label)
{
	struct ln l;
	start(&l, label);
	s_(&l, " MODE ");
	h_(&l, (uint32_t)query(c, 3, 0x02), 2);		/* 11 = active */
	s_(&l, " BOOTLUN ");
	h_(&l, (uint32_t)query(c, 3, 0x00), 2);
	s_(&l, " ICC ");
	h_(&l, (uint32_t)query(c, 3, 0x03), 2);
	s_(&l, " DEVINIT ");
	h_(&l, (uint32_t)query(c, 5, 0x01), 2);
	out(c, &l);
}

static int test_ready(struct ctx *c, uint32_t lun, const char *label, int tries)
{
	struct ln l;
	start(&l, label);
	trying(c, label);
	int r = scsi(c, lun, 0x00, 0, 0, 0, 0, tries);
	result(c, &l, r);
	out(c, &l);
	return r;
}

/* See why LUN 0 is not ready, wake the chip if needed, and check again. */
static int ensure_ready(struct ctx *c)
{
	struct ln l;

	power_line(c, "BEFORE");
	int lun0 = test_ready(c, 0, "TUR LUN0 ", 2);
	test_ready(c, 0xd0, "TUR DEVICE", 3);
	if (!lun0 && query(c, 3, 0x02) == 0x11)
		return 0;
	/*
	 * START STOP UNIT, power condition Active, to the UFS Device well known
	 * LUN. Changes the chip's power state only.
	 */
	start(&l, "WAKE      ");
	trying(c, "WAKE ...");
	result(c, &l, scsi(c, 0xd0, 0x1b, 0x10, 0, 0, 0, 4));
	out(c, &l);
	power_line(c, "AFTER ");
	return test_ready(c, 0, "TUR LUN0 ", 20);
}

static void inquiry(struct ctx *c)
{
	struct ln l;
	uint64_t d = c->buf + B_DATA;

	start(&l, "INQUIRY   ");
	int r = scsi(c, 0, 0x12, 36, 0, 36, d, 3);
	if (r)
		result(c, &l, r);
	else
		for (int i = 8; i < 36; i++)
			c_(&l, (char)rd8(d + i));
	out(c, &l);
}

/* ---- partition tables ---- */

struct part { uint32_t lun, first, blocks; };
/* indexes into the table of partitions we look for */
enum { P_CUST, P_BOOT, P_VBOOT, P_DTBO, P_MISC, P_COUNT };

/* A char table, not pointers: the stub is not relocated. */
static const char *part_name(int i)
{
	static const char names[P_COUNT][16] = {
		"cust", "boot_a", "vendor_boot_a", "dtbo_a", "misc"
	};
	return names[i];
}

/* Does the UTF-16 name at a equal s? */
static int name16(uint64_t a, const char *s)
{
	while (*s) {
		if (le16(a) != (unsigned char)*s++)
			return 0;
		a += 2;
	}
	return !le16(a);
}

static int scan_gpt(struct ctx *c, uint32_t lun, struct part *p)
{
	uint64_t data = c->buf + B_DATA;

	if (read10(c, lun, 1, 1, data) || !starts(data, "EFI PART"))
		return -1;
	uint32_t lba = le32(data + 72), count = le32(data + 80);
	if (le32(data + 76) || le32(data + 84) != 128 || count > 256)
		return -1;
	for (uint32_t i = 0; i < count; i++) {
		if (!(i % 32) && read10(c, lun, lba + i / 32, 1, data))
			return -1;
		uint64_t e = data + 128 * (i % 32);
		for (int k = 0; k < P_COUNT; k++) {
			if (p[k].blocks || !name16(e + 56, part_name(k)))
				continue;
			p[k].lun = lun;
			p[k].first = le32(e + 32);
			p[k].blocks = le32(e + 40) - p[k].first + 1;
		}
	}
	return 0;
}

static void scan_luns(struct ctx *c, struct part *p)
{
	struct ln l;
	uint64_t data = c->buf + B_DATA;

	for (uint32_t lun = 0; lun < 6 && !c->dead; lun++) {
		start(&l, "LUN ");
		d_(&l, lun);
		int r = scsi(c, lun, 0x25, 0, 0, 8, data, 4);	/* capacity */
		if (r) {
			result(c, &l, r);
		} else {
			x_(&l, " LAST ", be32(data));
			x_(&l, " BSIZE ", be32(data + 4));
			s_(&l, scan_gpt(c, lun, p) ? " NO GPT" : " GPT OK");
		}
		out(c, &l);
	}
	for (int k = 0; k < P_COUNT; k++) {
		start(&l, "  ");
		s_(&l, part_name(k));
		while (l.n < 17)
			c_(&l, ' ');
		if (!p[k].blocks) {
			s_(&l, "NOT FOUND");
		} else {
			s_(&l, "LUN ");
			d_(&l, p[k].lun);
			x_(&l, " LBA ", p[k].first);
			x_(&l, " N ", p[k].blocks);
		}
		out(c, &l);
	}
}

/* ---- ext4, read only ---- */

struct node { uint32_t mode, flags, size, root[15]; };

static int fs_read(struct ctx *c, const struct fs *f, uint32_t blk, uint32_t n, uint64_t to)
{
	if (blk >= f->blocks || n > f->blocks - blk)
		return -1;
	return read10(c, 0, f->first + blk, n, to) ? -1 : 0;
}

static int fs_mount(struct ctx *c, struct fs *f, const struct part *p)
{
	struct ln l;
	uint64_t d = c->buf + B_DATA, sb = d + 1024;

	f->first = p->first;
	f->blocks = p->blocks;
	if (fs_read(c, f, 0, 1, d) || le16(sb + 56) != 0xef53) {
		say(c, "EXT4      NOT FOUND ON CUST");
		return -1;
	}
	uint32_t incompat = le32(sb + 96);
	f->ipg = le32(sb + 40);
	f->isize = le16(sb + 88);
	f->dsize = (incompat & 0x80) ? le16(sb + 254) : 32;
	start(&l, "");
	x_(&l, "EXT4 UUID ", be32(sb + 104));
	x_(&l, " INCOMPAT ", incompat);
	x_(&l, " RO ", le32(sb + 100));
	out(c, &l);
	start(&l, "  BLOCKS ");
	d_(&l, le32(sb + 4));
	s_(&l, " FREE ");
	d_(&l, le32(sb + 12));
	s_(&l, (le16(sb + 58) & 1) ? " CLEAN" : " NOT CLEAN");
	if (incompat & 4)
		s_(&l, " JOURNAL NOT REPLAYED");
	out(c, &l);
	/* 4 KB blocks only; meta_bg moves the group descriptors */
	if (le32(sb + 24) != 2 || (incompat & 0x10) || !f->ipg || f->isize < 128 ||
	    f->isize > BLOCK || (f->isize & (f->isize - 1)) || f->dsize < 32 ||
	    (f->dsize & (f->dsize - 1)) || f->dsize > BLOCK) {
		say(c, "EXT4      LAYOUT NOT HANDLED");
		return -1;
	}
	if (le32(sb + 4) < f->blocks)
		f->blocks = le32(sb + 4);
	return 0;
}

static int fs_inode(struct ctx *c, const struct fs *f, uint32_t ino, struct node *n)
{
	uint32_t g = (ino - 1) / f->ipg, i = (ino - 1) % f->ipg;
	uint64_t gd = c->buf + B_GD, t = c->buf + B_INODE;

	if (!ino || fs_read(c, f, 1 + g / (BLOCK / f->dsize), 1, gd))
		return -1;
	gd += (g % (BLOCK / f->dsize)) * f->dsize;
	if (f->dsize >= 64 && le32(gd + 40))
		return -1;
	if (fs_read(c, f, le32(gd + 8) + i / (BLOCK / f->isize), 1, t))
		return -1;
	t += (i % (BLOCK / f->isize)) * f->isize;
	n->mode = le16(t);
	n->flags = le32(t + 32);
	n->size = le32(t + 4);
	for (int k = 0; k < 15; k++)
		n->root[k] = le32(t + 40 + 4 * k);
	return le32(t + 108) ? -1 : 0;		/* over 4 GB: not handled */
}

/*
 * Map file block lblk: *phys is the filesystem block (0 = hole or unwritten,
 * reads as zeros), *len the blocks that follow on from it. -1 if not handled.
 */
static int fs_map(struct ctx *c, const struct fs *f, const struct node *n, uint32_t lblk,
		  uint32_t *phys, uint32_t *len)
{
	uint64_t p = c->buf + B_ROOT;

	*phys = 0;
	*len = 1;
	if (!(n->flags & 0x80000))
		return -1;			/* no extents */
	for (int k = 0; k < 15; k++)
		wr32(p + 4 * k, n->root[k]);
	for (int level = 0; level < 6; level++) {
		uint32_t count = le16(p + 2), depth = le16(p + 6);
		uint64_t pick = 0;
		if (le16(p) != 0xf30a || count > (level ? 340u : 4u))
			return -1;
		for (uint32_t i = 0; i < count; i++) {
			uint64_t e = p + 12 + 12 * i;
			if (le32(e) > lblk)
				break;
			pick = e;
		}
		if (!pick)
			return 0;
		if (depth) {
			uint32_t child = le32(pick + 4);
			if (le16(pick + 8))
				return -1;
			p = c->buf + B_EXT;
			if (fs_read(c, f, child, 1, p))
				return -1;
			continue;
		}
		uint32_t first = le32(pick), size = le16(pick + 4), zero = 0;
		if (size > 32768) {
			size -= 32768;
			zero = 1;
		}
		if (lblk - first >= size)
			return 0;
		if (le16(pick + 6))
			return -1;
		*len = size - (lblk - first);
		if (!zero)
			*phys = le32(pick + 8) + (lblk - first);
		return 0;
	}
	return -1;
}

/* Read one file block (zeros for a hole). */
static int file_block(struct ctx *c, const struct fs *f, const struct node *n, uint32_t lblk,
		      uint64_t to)
{
	uint32_t phys, len;
	if (fs_map(c, f, n, lblk, &phys, &len))
		return -1;
	if (phys)
		return fs_read(c, f, phys, 1, to);
	for (uint32_t i = 0; i < BLOCK; i += 4)
		wr32(to + i, 0);
	return 0;
}

/*
 * Walk a directory. With a name: return its inode number, or 0. Without: put
 * the names into l, printing each full line.
 */
static uint32_t dir_walk(struct ctx *c, const struct fs *f, const struct node *dir,
			 const char *name, uint32_t namelen, struct ln *l)
{
	uint64_t d = c->buf + B_DIR;
	uint32_t blocks = dir->size / BLOCK, shown = 0;

	for (uint32_t b = 0; b < blocks && b < 64; b++) {
		if (file_block(c, f, dir, b, d))
			return 0;
		uint32_t off = 0;
		while (off + 8 <= BLOCK) {
			uint32_t ino = le32(d + off), rec = le16(d + off + 4);
			uint32_t n = rd8(d + off + 6), same = 1;
			if (rec < 8 || (rec & 3) || off + rec > BLOCK || 8 + n > rec)
				break;
			if (ino && n && name) {
				for (uint32_t i = 0; i < n && same; i++)
					same = i < namelen && rd8(d + off + 8 + i) == (unsigned char)name[i];
				if (same && n == namelen)
					return ino;
			} else if (ino && n && rd8(d + off + 8) != '.' && shown < 24) {
				if (l->n + n + 1 > COLS) {
					out(c, l);
					start(l, "  ");
				}
				for (uint32_t i = 0; i < n; i++)
					c_(l, (char)rd8(d + off + 8 + i));
				c_(l, ' ');
				shown++;
			}
			off += rec;
		}
	}
	return 0;
}

static int fs_find(struct ctx *c, const struct fs *f, const char *path, struct node *n)
{
	if (fs_inode(c, f, 2, n))
		return -1;
	while (*path) {
		uint32_t len = 0;
		if (*path == '/') {
			path++;
			continue;
		}
		while (path[len] && path[len] != '/')
			len++;
		if ((n->mode & 0xf000) != 0x4000)
			return -1;
		uint32_t ino = dir_walk(c, f, n, path, len, 0);
		if (!ino || fs_inode(c, f, ino, n))
			return -1;
		path += len;
	}
	return (n->mode & 0xf000) == 0x8000 ? 0 : -1;	/* regular file */
}

/* ---- boot.cfg and the test images ---- */

enum { F_BOOT, F_VBOOT, F_DTBO };

/* 32 bit little endian at any file offset, also across two blocks. */
static int file_word(struct ctx *c, const struct fs *f, const struct node *n, uint32_t off,
		     uint32_t *v)
{
	uint64_t d = c->buf + B_FILE;

	if (off > n->size || n->size - off < 4 || file_block(c, f, n, off / BLOCK, d))
		return -1;
	*v = 0;
	for (uint32_t i = 0; i < 4; i++) {
		if (i && !((off + i) % BLOCK) && file_block(c, f, n, (off + i) / BLOCK, d))
			return -1;
		*v |= rd8(d + (off + i) % BLOCK) << (8 * i);
	}
	return 0;
}

/* Count the device trees packed one after another in vendor_boot. */
static uint32_t count_dtbs(struct ctx *c, const struct fs *f, const struct node *n,
			   uint32_t off, uint32_t size)
{
	uint32_t count = 0, end = off + size, magic, len;

	while (off + 8 <= end && count < 64) {
		if (file_word(c, f, n, off, &magic) || swap32(magic) != DT_MAGIC ||
		    file_word(c, f, n, off + 4, &len))
			break;
		len = swap32(len);
		if (len < 40 || len > end - off)	/* packed: any length */
			break;
		off += len;
		count++;
	}
	return count;
}

/* Returns 0 if the file is there, fully mapped and has the right header. */
static int check_image(struct ctx *c, const struct fs *f, const char *path, int kind,
		       uint32_t *size)
{
	struct ln l;
	struct node n;
	uint64_t h = c->buf + B_FILE;
	int ok = 0;

	start(&l, path);
	trying(c, l.b);
	if (fs_find(c, f, path, &n)) {
		s_(&l, " NOT FOUND");
		out(c, &l);
		return -1;
	}
	*size = n.size;
	uint32_t blocks = n.size / BLOCK + !!(n.size % BLOCK), runs = 0, holes = 0;
	for (uint32_t b = 0; b < blocks;) {
		uint32_t phys, len;
		if (fs_map(c, f, &n, b, &phys, &len)) {
			s_(&l, " MAP FAILED");
			out(c, &l);
			return -1;
		}
		if (!phys)
			holes += len;
		runs++;
		b += len;
	}
	s_(&l, " ");
	d_(&l, n.size);
	s_(&l, " RUNS ");
	d_(&l, runs);
	if (holes) {
		s_(&l, " HOLES ");
		d_(&l, holes);
	}
	out(c, &l);
	start(&l, "  ");
	if (n.size < BLOCK || file_block(c, f, &n, 0, h)) {
		s_(&l, "TOO SMALL OR UNREADABLE");
	} else if (kind == F_BOOT) {
		uint32_t ver = le32(h + 40), ksize = le32(h + 8), rsize = le32(h + 12);
		uint32_t branch = 0, armd = 0;
		ok = starts(h, "ANDROID!") && ver == BOOT_VER &&
		     !file_word(c, f, &n, BLOCK + 4, &branch) &&
		     !file_word(c, f, &n, BLOCK + 56, &armd) && armd == 0x644d5241;
		x_(&l, "VER ", ver);
		x_(&l, " KERNEL ", ksize);
		x_(&l, " RD ", rsize);
		x_(&l, " B ", branch);
	} else if (kind == F_VBOOT) {
		uint32_t ver = le32(h + 8), page = le32(h + 12), rd = le32(h + 24);
		uint32_t hsize = le32(h + 2096), dsize = le32(h + 2100), bc = le32(h + 2124);
		uint32_t dtbs = 0;
		ok = starts(h, "VNDRBOOT") && ver == BOOT_VER && (page == 4096 || page == 2048) &&
		     rd < 0x20000000 && hsize < 0x10000 && dsize < 0x4000000;
		if (ok) {
			uint32_t off = (hsize + page - 1) / page * page +
				       (rd + page - 1) / page * page;
			dtbs = count_dtbs(c, f, &n, off, dsize);
			uint32_t word = 0;
			file_word(c, f, &n, off, &word);
			struct ln m;
			start(&m, "  ");
			x_(&m, "PAGE ", page);
			x_(&m, " DTB ", dsize);
			x_(&m, " AT ", off);
			x_(&m, " WORD ", swap32(word));
			out(c, &m);
			/* a full list, or one tree (skytool trim-dt) */
			ok = dtbs > 1 || (dtbs == 1 && swap32(word) == DT_MAGIC &&
					  !file_word(c, f, &n, off + 4, &word) &&
					  swap32(word) == dsize);
		}
		if (!dtbs) {
			struct ln m;
			start(&m, "  ");
			x_(&m, "PAGE ", page);
			x_(&m, " HDR ", hsize);
			x_(&m, " DTB ", dsize);
			out(c, &m);
		}
		x_(&l, "VER ", ver);
		x_(&l, " RD ", rd);
		x_(&l, " BOOTCONF ", bc);
		s_(&l, " DTBS ");
		d_(&l, dtbs);
	} else {
		uint32_t count = be32(h + 16);
		ok = be32(h) == 0xd7b7ab1e && count >= 1;
		x_(&l, "MAGIC ", be32(h));
		x_(&l, " TOTAL ", be32(h + 4));
		s_(&l, " ENTRIES ");
		d_(&l, count);
	}
	s_(&l, ok ? " OK" : " BAD");
	out(c, &l);
	return ok ? 0 : -1;
}

#ifdef DIAG
/* Sum of the 32 bit words of the first 1 MB, to compare with the PC copy. */
static void sum_1mb(struct ctx *c, const struct fs *f, const char *path)
{
	struct ln l;
	struct node n;
	uint64_t d = c->buf + B_DATA;
	uint32_t sum = 0, lblk = 0;

	if (fs_find(c, f, path, &n) || n.size < 0x100000)
		return;
	while (lblk < 256) {
		uint32_t phys, len;
		if (fs_map(c, f, &n, lblk, &phys, &len))
			return;
		if (len > CHUNK)
			len = CHUNK;
		if (len > 256 - lblk)
			len = 256 - lblk;
		if (phys) {
			if (fs_read(c, f, phys, len, d))
				return;
			for (uint32_t i = 0; i < len * BLOCK; i += 4)
				sum += rd32(d + i);
		}
		lblk += len;
	}
	start(&l, "");
	x_(&l, "SUM 1MB   ", sum);
	s_(&l, " (first boot image)");
	out(c, &l);
}

/* Time 8 MB of reads, and estimate how long loading "total" bytes takes. */
static void speed(struct ctx *c, const struct part *p, uint64_t total)
{
	struct ln l;
	uint32_t n = p->blocks < 2048 ? p->blocks : 2048;
	uint64_t begin = ticks();

	for (uint32_t i = 0; i + CHUNK <= n; i += CHUNK)
		if (read10(c, p->lun, p->first + i, CHUNK, c->buf + B_DATA)) {
			start(&l, "SPEED     64K READ FAILED");
			result(c, &l, 2);
			out(c, &l);
			return;
		}
	uint64_t ms = (ticks() - begin) * 1000 / c->hz;
	start(&l, "SPEED     8MB IN ");
	d_(&l, ms);
	s_(&l, " MS");
	if (total) {
		s_(&l, ", IMAGES IN ");
		d_(&l, total * ms / 0x800000);
		s_(&l, " MS");
	}
	out(c, &l);
}

#endif

/* Returns a bit mask: 1 ext4, 2 boot.cfg parsed, 4 all images good. */
static int cust_checks(struct ctx *c, const struct part *p)
{
	struct node n;
	struct ln l;
	uint64_t total = 0;
	int got = 0;

	if (fs_mount(c, &c->fs, p))
		goto timing;
	got = 1;
	if (!fs_inode(c, &c->fs, 2, &n)) {
		start(&l, "ROOT: ");
		dir_walk(c, &c->fs, &n, 0, 0, &l);
		out(c, &l);
	}
	if (fs_find(c, &c->fs, "/multiboot/boot.cfg", &n)) {
		say(c, "BOOT.CFG  NOT FOUND AT /multiboot/boot.cfg");
		goto timing;
	}
	if (!n.size || n.size > BLOCK || file_block(c, &c->fs, &n, 0, c->buf + B_TEXT)) {
		say(c, "BOOT.CFG  EMPTY, TOO BIG OR UNREADABLE");
		goto timing;
	}
	struct cfg *cfg = mem(c->buf + B_CFG);
	if (cfg_parse(mem(c->buf + B_TEXT), n.size, cfg)) {
		say(c, "BOOT.CFG  PARSE ERROR");
		goto timing;
	}
	got |= 2;
	c->cfg = cfg;
	start(&l, "BOOT.CFG  ENTRIES ");
	d_(&l, (uint32_t)cfg->n);
	s_(&l, " DEFAULT ");
	s_(&l, cfg->e[cfg->def].name);
	out(c, &l);
	for (int i = 0; i < cfg->n; i++) {
		struct entry *e = &cfg->e[i];
		start(&l, "ENTRY ");
		s_(&l, e->name);
		s_(&l, e->files ? " FILES " : " SLOT");
		s_(&l, e->image_set);
		out(c, &l);
	}
	for (int i = 0; i < cfg->n; i++) {	/* check the first files entry */
		struct entry *e = &cfg->e[i];
		uint32_t a = 0, b = 0, d = 0;
		if (!e->files)
			continue;
		int bad = check_image(c, &c->fs, e->boot, F_BOOT, &a);
		bad |= check_image(c, &c->fs, e->vendor_boot, F_VBOOT, &b);
		bad |= check_image(c, &c->fs, e->dtbo, F_DTBO, &d);
		if (!bad)
			got |= 4;
		total = (uint64_t)a + b + d;
#ifdef DIAG
		sum_1mb(c, &c->fs, e->boot);
#endif
		break;
	}
timing:
#ifdef DIAG
	speed(c, p, total);
#endif
	(void)total;
	return got;
}

#ifndef UFS_NO_SMMU
/* Does the storage controller see memory at its real address? */
#define S2CR_TYPE(v)	(((v) >> 16) & 3)

static int dma_is_direct(struct ctx *c)
{
	struct ln l;
	uint32_t n = rd32(SMMU_BASE + 0x20) & 0xff;
	if (n > 128)
		n = 128;
	for (uint32_t i = 0; i < n; i++) {
		uint32_t smr = rd32(SMMU_BASE + 0x800 + 4 * i);
		uint32_t mask = (smr >> 16) & 0x7fff;
		if (!(smr >> 31) || ((UFS_SID ^ smr) & ~mask & 0x7fff))
			continue;
		trying(c, "SMMU ...");
		uint32_t s2cr = rd32(SMMU_BASE + 0xc00 + 4 * i), sctlr = 0;
		int direct = S2CR_TYPE(s2cr) == 1;		/* bypass */
		start(&l, "");
		x_(&l, "S2CR      ", s2cr);
		if (!S2CR_TYPE(s2cr)) {
			uint32_t id1 = rd32(SMMU_BASE + 0x24);
			uint64_t page = (id1 >> 31) ? 0x10000 : 0x1000;
			uint64_t pages = 1ULL << (((id1 >> 28) & 7) + 1);
			uint32_t cbndx = s2cr & 0xff;
			uint64_t cb = SMMU_BASE + (pages + cbndx) * page;
			if (cbndx < (id1 & 0xff) && cb < SMMU_BASE + 0x100000) {
				sctlr = rd32(cb);
				direct = !(sctlr & 1);
				x_(&l, " CB SCTLR ", sctlr);
			}
		}
		out(c, &l);
		return direct;
	}
	return 0;
}
#endif

static int overlaps(const struct ctx *c, uint64_t a, uint64_t len)
{
	return a && a < c->buf + B_SIZE && a + len > c->buf;
}

static int storage(struct ctx *c)
{
	struct ln l;
	struct part p[P_COUNT];
	int got = 0;

	trying(c, "UFS ...");
	start(&l, "");
	x_(&l, "UFS CAP ", rd32(UFS_BASE + 0x00));
	x_(&l, " VER ", rd32(UFS_BASE + 0x08));
	x_(&l, " HCS ", rd32(UFS_BASE + 0x30));
	x_(&l, " HCE ", rd32(UFS_BASE + 0x34));
	out(c, &l);
	uint32_t lo = rd32(UFS_BASE + 0x50);
	uint64_t list = (uint64_t)rd32(UFS_BASE + 0x54) << 32 | lo;
	start(&l, "");
	x_(&l, "UTRL LO   ", lo);
	out(c, &l);

	/* controller on, device present, list ready and running, slot free */
	if (!(rd32(UFS_BASE + 0x34) & 1) || (rd32(UFS_BASE + 0x30) & 3) != 3 ||
	    !(rd32(UFS_BASE + 0x60) & 1) || (rd32(UFS_BASE + 0x58) >> SLOT) ||
	    list < 0x80000000ULL) {
		say(c, "UFS NOT READY");
		return 0;
	}
#ifndef UFS_NO_SMMU
	if (!dma_is_direct(c)) {
		say(c, "SMMU NOT DIRECT");
		return 0;
	}
#endif
	c->slot = list + 32 * SLOT;
	for (int k = 0; k < P_COUNT; k++)
		p[k].lun = p[k].first = p[k].blocks = 0;
	if (!ensure_ready(c))
		got |= 1;
	inquiry(c);
	scan_luns(c, p);		/* even if LUN 0 is not ready */
	if (p[P_CUST].blocks && !p[P_CUST].lun)
		got |= 2 | cust_checks(c, &p[P_CUST]) << 2;
	return got;
}

/* ---- boot the images on cust ---- */

#define MB2		0x200000ULL
#define UP(n, a)	(((n) + (a) - 1) / (a) * (a))
#define BIG_CHUNK	64		/* blocks per read when loading */

struct plan {
	struct node boot, vboot;
	uint64_t kernel, ramdisk, temp, dt, initrd_end, image_size;
	uint32_t ksize, gsize, vsize, voff;
};

static int hits(const struct range *r, uint64_t from, uint64_t to)
{
	return from < r->to && to > r->from;
}

/*
 * A free 2 MB aligned window below 4 GB: inside one RAM bank and clear of the
 * reserved memory, the device tree, ABL's ramdisk, the running kernel and us.
 */
static uint64_t find_free(const struct ctx *c, const struct boot_info *bi, uint64_t need)
{
	struct range own[3];

	own[0].from = bi->fdt;
	own[0].to = bi->fdt + UP(bi->fdt_size, MB2);
	own[1].from = bi->initrd;
	own[1].to = bi->initrd_end;
	own[2].from = dma_base() - 0x8000000;	/* the kernel we sit behind */
	own[2].to = c->buf + B_SIZE;
	if (bi->full || !bi->nram || !bi->nresv)
		return 0;
	for (int pass = 0; pass < 2; pass++) {
		uint64_t at = pass ? 0xa0000000ULL : 0xc0000000ULL;
		for (; at + need <= 0x100000000ULL; at += MB2) {
			int ok = 0, bad = 0;
			for (uint32_t i = 0; i < bi->nram; i++)
				ok |= at >= bi->ram[i].from && at + need <= bi->ram[i].to;
			for (uint32_t i = 0; i < bi->nresv; i++)
				bad |= hits(&bi->resv[i], at, at + need);
			for (int i = 0; i < 3; i++)
				bad |= hits(&own[i], at, at + need);
			if (ok && !bad)
				return at;
		}
	}
	return 0;
}

#ifdef VOL_UP_PPID
static uint64_t spmi_channel(uint32_t ppid);
static int spmi_status(uint64_t ch, uint64_t hz);
/* The pin behind the PMIC, or -1 if it cannot be read. */
static int vol_up_pin(void)
{
	uint64_t ch = spmi_channel(VOL_UP_PPID);
	int v = ch ? spmi_status(ch, tick_hz()) : -1;
	return v < 0 ? -1 : v & 1;
}
#endif

/* Read the headers and choose addresses. Writes nothing outside our buffers. */
static const char *make_plan(struct ctx *c, const struct boot_info *bi, struct plan *p)
{
	uint64_t h = c->buf + B_FILE;
	const struct entry *e = c->pick;

	if (!e)
		return "NO GOOD FILES ENTRY";
#ifdef VOL_UP_PPID
	if (vol_up_pin() < 0)	/* no way to cancel */
		return "VOLUME UP CANNOT BE READ";
#endif
	if (!e->dtb[0] || !e->drop[0])
		return "ENTRY NEEDS dtb AND drop IN boot.cfg";
	if (!e->has_sum_dtb || !e->has_sum_drop)
		return "ENTRY NEEDS sum_dtb AND sum_drop IN boot.cfg";
	if (c->dead)
		return "STORAGE TIMED OUT";
	if (!bi->start_at || !bi->end_at || (bi->start_len != 4 && bi->start_len != 8) ||
	    (bi->end_len != 4 && bi->end_len != 8))
		return "NO INITRD IN DEVICE TREE";
	if (fs_find(c, &c->fs, e->boot, &p->boot) || file_block(c, &c->fs, &p->boot, 0, h))
		return "CANNOT READ BOOT";
	p->ksize = le32(h + 8);
	p->gsize = le32(h + 12);
	if (file_block(c, &c->fs, &p->boot, 1, h))
		return "CANNOT READ KERNEL";
#ifdef KERNEL_419
	/* 4.19 must sit this far after a 2 MB boundary (0x80000); newer kernels say 0 */
	uint32_t text = le32(h + 8);
	if (text >= MB2 || text % BLOCK)
		return "KERNEL HEADER NOT HANDLED";
#else
	const uint32_t text = 0;
#endif
	if (le32(h + 56) != 0x644d5241 || le32(h + 8) != text || le32(h + 12) || le32(h + 20))
		return "KERNEL HEADER NOT HANDLED";
	p->image_size = le32(h + 16);
	/* a kernel that carries this loader would load itself for ever */
	uint32_t from = 4;
	uint32_t branch = le32(h + 4);
#ifdef KERNEL_419
	if (branch >> 26 != 5) {	/* no EFI header (4.19): the first word is the branch */
		from = 0;
		branch = le32(h);
	}
#endif
	if (branch >> 26 == 5 && !(branch & 0x02000000)) {
		uint32_t to = from + 4 * (branch & 0x03ffffff), word = 0;
		if (!(to % BLOCK) && !file_word(c, &c->fs, &p->boot, BLOCK + to, &word) &&
		    (word & 0x9f00001f) == 0x10000009)
			return "KERNEL ALREADY HAS THE LOADER";
	}
	if (fs_find(c, &c->fs, e->vendor_boot, &p->vboot) ||
	    file_block(c, &c->fs, &p->vboot, 0, h))
		return "CANNOT READ VENDOR_BOOT";
	p->vsize = le32(h + 24);
	p->voff = (uint32_t)UP(le32(h + 2096), BLOCK);
	if (le32(h + 12) != BLOCK)
		return "VENDOR_BOOT PAGE NOT 4096";
	if (!p->ksize || p->ksize > 0x8000000 || p->gsize > 0x4000000 || !p->vsize ||
	    p->vsize > 0x8000000 || p->image_size < 0x10000 || p->image_size > 0x10000000)
		return "BAD SIZE IN HEADER";
	/* sky's kernel file is longer than image_size: make room for the larger */
	uint64_t klen = UP(text + (p->image_size > p->ksize ? p->image_size : (uint64_t)p->ksize), MB2);
	uint64_t rlen = UP((uint64_t)p->vsize + p->gsize + 0x10000, MB2);
	uint64_t tlen = UP((uint64_t)p->gsize + BLOCK, MB2);
	p->kernel = find_free(c, bi, klen + rlen + tlen + DT_AREA);
	if (!p->kernel)
		return "NO FREE MEMORY FOUND";
	p->ramdisk = p->kernel + klen;
	p->temp = p->ramdisk + rlen;
	p->dt = p->temp + tlen;
	p->kernel += text;
	return 0;
}

static void plan_lines(struct ctx *c, const struct plan *p)
{
	struct ln l;
	start(&l, "");
	x_(&l, "KERNEL ", (uint32_t)p->kernel);
	x_(&l, " RAMDISK ", (uint32_t)p->ramdisk);
	x_(&l, " TEMP ", (uint32_t)p->temp);
	out(c, &l);
}

/* Read part of a file (from a block boundary) to memory, in whole blocks. */
static int load_file(struct ctx *c, const struct node *n, uint32_t off, uint32_t size, uint64_t to)
{
	if (off % BLOCK || off > n->size || size > n->size - off)
		return -1;
	uint32_t b = off / BLOCK, end = b + (uint32_t)UP(size, BLOCK) / BLOCK;
	while (b < end) {
		uint32_t phys, len;
		if (fs_map(c, &c->fs, n, b, &phys, &len))
			return -1;
		if (len > end - b)
			len = end - b;
		if (len > BIG_CHUNK)
			len = BIG_CHUNK;
		if (phys) {
			if (fs_read(c, &c->fs, phys, len, to))
				return -1;
		} else {
			for (uint32_t i = 0; i < len * BLOCK; i += 4)
				wr32(to + i, 0);
		}
		to += (uint64_t)len * BLOCK;
		b += len;
	}
	return 0;
}

static void copy_mem(uint64_t to, uint64_t from, uint32_t n)
{
	for (; n && (to & 3); n--)
		wr8(to++, rd8(from++));
	if (!((to | from) & 7)) {
		uint32_t big = n & ~63u;
		copy_fast(to, from, big);
		to += big, from += big, n -= big;
		for (; n >= 8; n -= 8, to += 8, from += 8)
			wr64(to, rd64(from));
	}
	for (; n >= 4; n -= 4, to += 4, from += 4)
		wr32(to, le32_fast(from));
	for (; n; n--)
		wr8(to++, rd8(from++));
}

#ifdef USERDEBUG
/* The panel as the bootloader left it (its logo), kept in free memory while the menu is on the screen. */
#ifdef PANEL_PIXELS
#define LOGO_AT		PANEL_BASE
#define LOGO_SIZE	(4u * PANEL_PIXELS)
#else
#define LOGO_AT		FB_BASE
#define LOGO_SIZE	(4u * FB_W * SCREEN_END)
#endif

static void logo_save(struct ctx *c, const struct boot_info *bi)
{
	c->logo = find_free(c, bi, LOGO_SIZE);
	if (c->logo)
		copy_mem(c->logo, LOGO_AT, LOGO_SIZE);
}

/* Before anything is loaded: a ROM's files may go where the copy is. No copy: a black screen. */
static void logo_show(struct ctx *c)
{
	if (c->logo)
		copy_mem(LOGO_AT, c->logo, LOGO_SIZE);
	else
		for (uint32_t i = 0; i < LOGO_SIZE; i += 4)
			wr32(LOGO_AT + i, 0xff000000u);
}
#endif

/* Order sensitive sum of 32 bit words, the last one padded with zeros. */
static uint32_t sum_mem(uint64_t a, uint32_t n)
{
	uint32_t h = 0, i = 0, tail = 0;
	if (!(a & 7))
		for (; i + 8 <= n; i += 8) {
			uint64_t v = rd64(a + i);
			h = (h * 31 + (uint32_t)v) * 31 + (uint32_t)(v >> 32);
		}
	for (; i + 4 <= n; i += 4)
		h = h * 31 + rd32(a + i);
	for (uint32_t k = 0; i + k < n; k++)
		tail |= rd8(a + i + k) << (8 * k);
	return (n & 3) ? h * 31 + tail : h;
}

/* Show a sum and compare it with boot.cfg's. -1 on a mismatch. */
static int check_sum(struct ctx *c, const char *label, int i, uint64_t a, uint32_t n)
{
	struct ln l;
	uint32_t got = sum_mem(a, n);
	start(&l, label);
	x_(&l, "", got);
	int bad = (c->pick->has & (1 << i)) && c->pick->sum[i] != got;
	s_(&l, bad ? " WRONG" : (c->pick->has & (1 << i)) ? " MATCHES boot.cfg" : " (none in boot.cfg)");
	out(c, &l);
	return bad ? -1 : 0;
}

static void put8(uint64_t *to, uint32_t *sum, uint32_t v)
{
	wr8((*to)++, v);
	*sum += v;
}

/* Length of the key at the start of a bootconfig line. */
static uint32_t key_len(uint64_t a, uint32_t max)
{
	uint32_t n = 0;
	for (; n < max; n++) {
		uint32_t ch = rd8(a + n);
		if (ch <= ' ' || ch == '=' || ch == '+' || ch == ':')
			break;
	}
	return n;
}

/* Does any line of the block set the key at "key"? */
static int sets_key(uint64_t block, uint32_t len, uint64_t key, uint32_t klen)
{
	for (uint32_t i = 0; klen && i < len; i++) {
		if ((i && rd8(block + i - 1) != '\n') || key_len(block + i, len - i) != klen)
			continue;
		uint32_t k = 0;
		while (k < klen && rd8(block + i + k) == rd8(key + k))
			k++;
		if (k == klen)
			return 1;
	}
	return 0;
}

/* Copy bootconfig lines, leaving out ours, the fatal target and keys of "over". */
/* Is the key at "key" named by a "k <key>" line of the drop list? */
static int listed_key(uint64_t list, uint32_t len, uint64_t key, uint32_t n)
{
	for (uint32_t i = 0; i < len;) {
		uint32_t e = i;
		while (e < len && rd8(list + e) != '\n')
			e++;
		if (n && e - i == n + 2 && rd8(list + i) == 'k' && rd8(list + i + 1) == ' ') {
			uint32_t j = 0;
			while (j < n && rd8(list + i + 2 + j) == rd8(key + j))
				j++;
			if (j == n)
				return 1;
		}
		i = e + 1;
	}
	return 0;
}

static void put_lines(uint64_t *to, uint32_t *sum, uint64_t p, uint32_t size, int drop_fatal,
		      uint64_t over, uint32_t over_len, uint64_t gone, uint32_t gone_len)
{
	for (uint32_t i = 0; i < size;) {
		int drop = drop_fatal && (starts(p + i, "androidboot.init_fatal_reboot_target") ||
					  starts(p + i, "androidboot.sky_"));
		uint32_t k = key_len(p + i, size - i);
		drop = drop || sets_key(over, over_len, p + i, k) || listed_key(gone, gone_len, p + i, k);
		uint32_t ch;
		do {
			ch = rd8(p + i++);
			if (!drop)
				put8(to, sum, ch);
		} while (ch != '\n' && i < size);
	}
}

/*
 * ABL's bootconfig, without init_fatal_reboot_target, plus a mark that shows in
 * Android as ro.boot.sky_loader. "rom" (may be empty) is the test vendor_boot's
 * bootconfig: its keys replace ABL's, and "drop" removes the main ROM's. Returns the new end of the initrd, or 0.
 */
static uint64_t add_bootconfig(const struct boot_info *bi, uint64_t at, const char *key,
			       const char *name, const char *more, int drop_fatal,
			       uint64_t rom, uint32_t rom_len, uint64_t drop, uint32_t drop_len)
{
	uint64_t e = bi->initrd_end;
	if (!in_ram(e) || !starts(e - 12, "#BOOTCONFIG\n"))
		return 0;
	uint32_t size = le32(e - 20), sum = 0;
	if (size > 0x7000 || size + 20 > e - bi->initrd)
		return 0;
	uint64_t p = e - 20 - size, to = at;
	while (size && !rd8(p + size - 1))
		size--;
	while (rom_len && !rd8(rom + rom_len - 1))
		rom_len--;
	/* our line goes first: Linux stops reading at a NUL, wherever it is */
	for (const char *s = key; *s; s++)
		put8(&to, &sum, (unsigned char)*s);
	for (; *name; name++) {
		char k = *name == ' ' ? '_' : *name;
		if ((k >= 'a' && k <= 'z') || (k >= 'A' && k <= 'Z') || (k >= '0' && k <= '9') ||
		    k == '_' || k == '-')
			put8(&to, &sum, (unsigned char)k);
	}
	put8(&to, &sum, '\n');
	for (; *more; more++)	/* whole lines, each ending in a newline */
		put8(&to, &sum, (unsigned char)*more);
	put_lines(&to, &sum, rom, rom_len, 1, 0, 0, 0, 0);
	if (rd8(to - 1) != '\n')
		put8(&to, &sum, '\n');
	put_lines(&to, &sum, p, size, drop_fatal, rom, rom_len, drop, drop_len);
	if (rd8(to - 1) != '\n')
		put8(&to, &sum, '\n');
	uint32_t len = (uint32_t)(to - at), unused = 0;
	for (int i = 0; i < 4; i++)
		put8(&to, &unused, (len >> (8 * i)) & 0xff);
	for (int i = 0; i < 4; i++)
		put8(&to, &unused, (sum >> (8 * i)) & 0xff);
	for (const char *s = "#BOOTCONFIG\n"; *s; s++)
		put8(&to, &unused, (unsigned char)*s);
	return to;
}

#define ADDED_MAX	512	/* longest value of sky_cmdline */
#define NAMES_MAX	256	/* longest value of sky_bc_replaced */

static char *put_str(char *to, const char *s)
{
	while (*s)
		*to++ = *s++;
	return to;
}

#ifndef CMDLINE_ONLY
static char *put_dec(char *to, uint32_t v)
{
	struct ln l;
	start(&l, "");
	d_(&l, v);
	return put_str(to, l.b);
}

/* One character of a quoted bootconfig value: no quote or control byte. */
static char quotable(uint32_t ch)
{
	return ch == '"' ? '\'' : ch < 0x20 || ch > 0x7e ? '?' : (char)ch;
}

/*
 * Count the block's settings that reach the test ROM. A key that "over" sets is
 * not counted; if "names" is given, it is listed there instead (NAMES_MAX).
 */
static uint32_t bc_count(uint64_t p, uint32_t size, uint64_t over, uint32_t over_len,
			 char **names)
{
	uint32_t count = 0, used = 0;
	int full = 0;
	for (uint32_t i = 0, next; i < size; i = next) {
		for (next = i; next < size && rd8(p + next) != '\n'; next++)
			;
		next++;
		uint32_t k = key_len(p + i, size - i);
		if (!k || rd8(p + i) == '#' || starts(p + i, "androidboot.init_fatal_reboot_target") ||
		    starts(p + i, "androidboot.sky_"))
			continue;
		if (!sets_key(over, over_len, p + i, k)) {
			count++;
			continue;
		}
		if (!names || full)
			continue;
		if (used + k + 1 > NAMES_MAX) {
			*names = put_str(*names, ",+more");
			full = 1;
			continue;
		}
		if (used)
			*(*names)++ = ',';
		for (uint32_t j = 0; j < k; j++)
			*(*names)++ = quotable(rd8(p + i + j));
		used += k + 1;
	}
	return count;
}

/*
 * The sky_* lines that follow sky_loader, seen in Android as ro.boot.sky_*:
 * what was built from what. ABL's settings appear by key name only, never by
 * value: its values hold the serial number.
 */
static void sky_report(char *to, const struct boot_info *bi, const char *added,
		       uint64_t rom, uint32_t rom_len)
{
	uint64_t e = bi->initrd_end, p = 0;
	uint32_t size = 0;
	if (in_ram(e) && starts(e - 12, "#BOOTCONFIG\n")) {
		size = le32(e - 20);
		if (size > 0x7000 || size + 20 > e - bi->initrd)
			size = 0;	/* add_bootconfig refuses it */
		p = e - 20 - size;
	}
	to = put_str(to, "androidboot.sky_build=" BUILD "\nandroidboot.sky_tree=own\n");

	to = put_str(to, "androidboot.sky_cmdline=\"");
	uint32_t n = 0;
	for (; added[n] && n < ADDED_MAX; n++)
		*to++ = quotable((unsigned char)added[n]);
	to = put_str(to, added[n] ? " +more\"" : n ? "\"" : "none\"");

	to = put_str(to, "\nandroidboot.sky_bc_rom=");
	to = put_dec(to, bc_count(rom, rom_len, 0, 0, 0));
	to = put_str(to, "\nandroidboot.sky_bc_abl=");
	to = put_dec(to, bc_count(p, size, rom, rom_len, 0));
	to = put_str(to, "\nandroidboot.sky_bc_replaced=\"");
	char *names = to;
	bc_count(p, size, rom, rom_len, &names);
	to = names == to ? put_str(to, "none") : names;
	to = put_str(to, "\"\n");
	*to = 0;
}
#endif

static void set_dt(uint64_t at, uint32_t len, uint64_t v)
{
	if (len == 8) {
		wr32(at, swap32((uint32_t)(v >> 32)));
		at += 4;
	}
	wr32(at, swap32((uint32_t)v));
}

#ifdef VOL_UP_PPID
static int vol_up(void) { return !vol_up_pin(); }
#else
static int vol_up(void) { return !(rd32(VOL_UP_IN) & 1); }
#endif

/*
 * A cust boot fell back: note why, as ro.boot.sky_log. The main ROM's ramdisk is
 * copied to free memory with one line added to its bootconfig. The device tree
 * is changed last, and only if the copy reads back equal.
 */
static const char *save_reason(struct ctx *c, const struct boot_info *bi, const char *why)
{
	if ((bi->start_len != 4 && bi->start_len != 8) || (bi->end_len != 4 && bi->end_len != 8) ||
	    bi->initrd_end <= bi->initrd || bi->initrd_end - bi->initrd > 0x8000000)
		return "NO USABLE INITRD IN DEVICE TREE";
	uint32_t n = (uint32_t)(bi->initrd_end - bi->initrd);
	if (n < 20 || !starts(bi->initrd_end - 12, "#BOOTCONFIG\n"))
		return "NO BOOTCONFIG AT INITRD END";
	uint32_t size = le32(bi->initrd_end - 20);
	if (size > 0x7000 || size > n - 20)
		return "BOOTCONFIG TOO BIG";
	uint64_t to = find_free(c, bi, (uint64_t)n + 0x10000);
	if (!to)
		return "NO FREE MEMORY";
	copy_mem(to, bi->initrd, n);
	if (sum_mem(to, n) != sum_mem(bi->initrd, n))
		return "COPY DOES NOT MATCH";
	/* the new bootconfig replaces the copied one: same place, one more line */
	uint64_t end = add_bootconfig(bi, to + n - 20 - size, "androidboot.sky_log=", why, "", 0, 0, 0, 0, 0);
	if (!end)
		return "BOOTCONFIG NOT WRITTEN";
	flush(to, (uint32_t)(end - to));
	set_dt(bi->start_at, bi->start_len, to);
	set_dt(bi->end_at, bi->end_len, end);
	flush(bi->fdt, (uint32_t)bi->fdt_size);
	return 0;
}

static void log_fallback(struct ctx *c, const struct boot_info *bi, const char *why)
{
	const char *no = save_reason(c, bi, why);
	struct ln l;
	start(&l, no ? "REASON NOT SAVED: " : "REASON SAVED: ro.boot.sky_log");
	if (no)
		s_(&l, no);
	out(c, &l);
}

/* ---- the cust device tree pair: loaded and shown, not used yet ---- */

/* What a cust boot with its own tree needs besides the kernel and ramdisks. */
struct own { uint64_t tree, rom_bc, drop; uint32_t rom_bc_len, drop_len; const char *added; char *report; };

#define ARGS_MAX	2048	/* arm64 COMMAND_LINE_SIZE */

#ifndef CMDLINE_ONLY
/* Load the ROM's vendor bootconfig: its keys replace ABL's. */
static int load_rom_bc(struct ctx *c, const struct plan *p, struct own *o, uint64_t at)
{
	uint64_t h = c->buf + B_FILE;

	if (file_block(c, &c->fs, &p->vboot, 0, h))
		return -1;
	uint32_t dsize = le32(h + 2100), tsize = le32(h + 2112), bsize = le32(h + 2124);
	if (bsize > 0x4000 || dsize > 0x4000000 || tsize > 0x10000)
		return -1;
	uint32_t off = (uint32_t)(p->voff + UP(p->vsize, BLOCK) + UP(dsize, BLOCK) +
				  UP(tsize, BLOCK));
	if (bsize && load_file(c, &p->vboot, off, bsize, at))
		return -1;
	o->rom_bc = at;
	o->rom_bc_len = bsize;
	return 0;
}
#else
/* What add_bootconfig's first lines say on sky, as cmdline words. */
static void marks(char *to, const char *name)
{
	to = put_str(to, "androidboot.sky_loader=");
	for (; *name; name++)
		if ((*name >= 'a' && *name <= 'z') || (*name >= 'A' && *name <= 'Z') ||
		    (*name >= '0' && *name <= '9') || *name == '_' || *name == '-')
			*to++ = *name;
	to = put_str(to, " androidboot.sky_build=" BUILD " androidboot.sky_tree=own");
	*to = 0;
}
#endif

/*
 * entry "dtb": the prepared tree gets ABL's values, and the test vendor_boot's
 * cmdline is added to bootargs. Its bootconfig is loaded for later.
 * Returns 0, or why it cannot be used.
 */
static const char *load_own(struct ctx *c, const struct boot_info *bi, const struct plan *p,
			    struct own *o)
{
	struct node n;
	struct ln l;
	uint64_t tree = p->dt, scratch = p->dt + DT_MAX;
	uint64_t extra = scratch + DT_MAX, h = c->buf + B_FILE;
	uint64_t begin = ticks(), bad = 0;

	if (fs_find(c, &c->fs, c->pick->dtb, &n))
		return "DTB FILE NOT FOUND";
	if (n.size < 40 || n.size > DT_MAX || load_file(c, &n, 0, n.size, tree))
		return "DTB FILE BAD";
	uint32_t sum = sum_mem(tree, n.size);
	start(&l, "OWN DTB   ");
	d_(&l, n.size);
	x_(&l, " SUM ", sum);
	out(c, &l);
	if (sum != c->pick->sum_dtb)
		return "SUM OF DTB DOES NOT MATCH boot.cfg";
	trying(c, "ADDING ABL VALUES ...");
	const void *abl = ptr(bi->fdt);
	void *t = ptr(tree);
	if (sky_layout_ok(t, n.size) || fdt_check_header(t) || fdt_open_into(t, t, DT_MAX))
		return "DTB FILE BAD";
	if (!fdt_getprop(t, 0, "sky,prepared", 0))
		return "DTB NOT MADE BY SKYTOOL";
	if (sky_fixup(t, abl))
		return "ADDING ABL VALUES FAILED";
	if (sky_reserved_covers(t, abl, &bad)) {
		start(&l, "NOT RESERVED IN ROM TREE: ");
		x_(&l, "", (uint32_t)(bad >> 32));
		x_(&l, "", (uint32_t)bad);
		out(c, &l);
		return "ROM TREE MISSES FIRMWARE MEMORY";
	}
	if (sky_reserved_hits(t, p->kernel, p->dt + DT_AREA))
		return "ROM TREE RESERVES OUR MEMORY";

	/* main.drop is read and checked, but not applied */
	if (fs_find(c, &c->fs, c->pick->drop, &n) || !n.size || n.size > DROP_MAX ||
	    load_file(c, &n, 0, n.size, extra + 0x10000))
		return "DROP LIST NOT READ";
	if (sum_mem(extra + 0x10000, n.size) != c->pick->sum_drop)
		return "SUM OF DROP LIST DOES NOT MATCH boot.cfg";
	o->drop = extra + 0x10000;
	o->drop_len = n.size;
	/* this device keeps its cmdline in the vendor_boot header, at 28 */
	if (file_block(c, &c->fs, &p->vboot, 0, h))
		return "CANNOT READ VENDOR CMDLINE";
#ifdef CMDLINE_ONLY
	char mark[CFG_STR + 80];
	marks(mark, c->pick->name);
	if (sky_args(t, abl, "", 0, mark, sizeof(mark),
#else
	if (sky_args(t, abl, "", 0, "", 0,
#endif
		     ptr(h + 28), 2048, ptr(scratch), ARGS_MAX))
		return "CMDLINE DOES NOT FIT";
	/* the line is still in scratch: what follows ABL's words was added */
	char *line = ptr(scratch);
	int abl_len = sky_abl_len(abl, line, ARGS_MAX);
	if (abl_len < 0)
		return "CMDLINE DOES NOT FIT";
	o->added = line + abl_len + (line[abl_len] == ' ');
	o->report = ptr(extra + 0x20000);
	o->tree = tree;
#ifndef CMDLINE_ONLY
	if (load_rom_bc(c, p, o, extra))
		return "CANNOT READ VENDOR BOOTCONFIG";
#endif
	start(&l, "ABL VALUES ADDED IN ");
	d_(&l, (ticks() - begin) * 1000 / c->hz);
	s_(&l, " MS");
	out(c, &l);
	return 0;
}

/* Put the final initrd in our tree and close it up. */
static int finish_own(const struct own *o, uint64_t from, uint64_t end)
{
	void *t = ptr(o->tree);
	int node = fdt_path_offset(t, "/chosen");

	if (node < 0 || fdt_setprop_u64(t, node, "linux,initrd-start", from) ||
	    fdt_setprop_u64(t, node, "linux,initrd-end", end) || fdt_pack(t))
		return -1;
	flush(o->tree, fdt_totalsize(t));
	return 0;
}

#ifndef USERDEBUG
/* eng: the kernel command line as it will be, without the words that identify the phone. */
static void show_args(struct ctx *c, uint64_t tree)
{
	int len = 0, node = fdt_path_offset(ptr(tree), "/chosen");
	const char *s = node < 0 ? 0 : fdt_getprop(ptr(tree), node, "bootargs", &len);
	struct ln l;
	int used = 0;

	start(&l, "ARGS ");
	for (int i = 0; s && i < len && s[i];) {
		char word[COLS - 4];
		int n = 0, all = 0;
		for (; i < len && s[i] && s[i] != ' '; i++, all++)
			if (n < COLS - 8)
				word[n++] = s[i];
		word[n] = 0;
		while (i < len && s[i] == ' ')
			i++;
		if (!all || ui_has(word, "serialno") || ui_has(word, "cpuid") || ui_has(word, "mac"))
			continue;
		if (used && used + n + 7 > COLS) {
			out(c, &l);
			start(&l, "  ");
			used = 0;
		}
		s_(&l, word);
		s_(&l, " ");
		used += n + 1;
	}
	out(c, &l);
}
#endif

/*
 * Load kernel and ramdisks from cust and start them with the entry's own tree.
 * The screen keeps the phone's logo; only a failure is shown.
 * Returns only if something failed: the main ROM boots then.
 */
static void boot_cust(struct ctx *c, const struct boot_info *bi)
{
	struct plan p;
	struct ln l;

	clear_screen();
	DBG(ui_debug("Starting Dualbooted ROM"));
	c->line = 0;
	UI(log_clear());
	say(c, "SKY LOADER " BUILD "  BOOT FROM CUST");
	uint32_t size;
	int bad = check_image(c, &c->fs, c->pick->boot, F_BOOT, &size);
	bad |= check_image(c, &c->fs, c->pick->vendor_boot, F_VBOOT, &size);
	bad |= check_image(c, &c->fs, c->pick->dtbo, F_DTBO, &size);
	const char *why = "FILES FAILED THE CHECK";
	if (bad)
		goto fail;
	why = make_plan(c, bi, &p);
	if (why)
		goto fail;
	start(&l, "ENTRY     ");
	s_(&l, c->pick->name);
	out(c, &l);
	start(&l, "");
	x_(&l, "SIZES K ", p.ksize);
	x_(&l, " IMG ", (uint32_t)p.image_size);
	x_(&l, " VRD ", p.vsize);
	x_(&l, " RD ", p.gsize);
	out(c, &l);
	plan_lines(c, &p);
	uint64_t begin = ticks();
	trying(c, "LOADING KERNEL ...");
	why = "KERNEL LOAD FAILED";
	if (load_file(c, &p.boot, BLOCK, p.ksize, p.kernel))
		goto fail;
	start(&l, "KERNEL    LOADED IN ");
	d_(&l, (ticks() - begin) * 1000 / c->hz);
	s_(&l, " MS");
	out(c, &l);
	trying(c, "LOADING RAMDISKS ...");
	why = "RAMDISK LOAD FAILED";
	if (load_file(c, &p.vboot, p.voff, p.vsize, p.ramdisk) ||
	    load_file(c, &p.boot, BLOCK + (uint32_t)UP(p.ksize, BLOCK), p.gsize, p.temp))
		goto fail;
	why = "SUM DOES NOT MATCH boot.cfg";
	int wrong = check_sum(c, "SUM KERNEL    ", 0, p.kernel, p.ksize);
	wrong |= check_sum(c, "SUM VRAMDISK  ", 1, p.ramdisk, p.vsize);
	wrong |= check_sum(c, "SUM RAMDISK   ", 2, p.temp, p.gsize);
	if (wrong)
		goto fail;
	copy_mem(p.ramdisk + p.vsize, p.temp, p.gsize);
	start(&l, "ALL LOADED AND CHECKED IN ");
	d_(&l, (ticks() - begin) * 1000 / c->hz);
	s_(&l, " MS");
	out(c, &l);
	uint32_t total = p.vsize + p.gsize;
#ifdef DIAG
	/* with stock copies this must say SAME: it proves every byte was read right */
	uint32_t diff = total;
	trying(c, "COMPARING ...");
	if (!(bi->initrd & 3) && bi->initrd_end - bi->initrd >= total) {
		diff = 0;
		for (uint32_t i = 0; i + 4 <= total; i += 4)
			diff += rd32(p.ramdisk + i) != rd32(bi->initrd + i);
		for (uint32_t i = total & ~3u; i < total; i++)
			diff += rd8(p.ramdisk + i) != rd8(bi->initrd + i);
	}
	start(&l, "VS ABL    ");
	s_(&l, diff ? "DIFFERENT, WORDS " : "SAME");
	if (diff)
		d_(&l, diff);
	out(c, &l);
#endif
	struct own o = { 0 };
	why = load_own(c, bi, &p, &o);
	if (why)
		goto fail;
#ifdef CMDLINE_ONLY
	p.initrd_end = p.ramdisk + total;
#else
	why = "BOOTCONFIG FAILED";
	sky_report(o.report, bi, o.added, o.rom_bc, o.rom_bc_len);
	p.initrd_end = add_bootconfig(bi, p.ramdisk + total, "androidboot.sky_loader=",
				      c->pick->name, o.report, 1, o.rom_bc, o.rom_bc_len, 0, 0);
	if (!p.initrd_end)
		goto fail;
#endif
	flush(p.ramdisk, (uint32_t)(p.initrd_end - p.ramdisk));
	why = "DEVICE TREE UPDATE FAILED";
	if (finish_own(&o, p.ramdisk, p.initrd_end))
		goto fail;
	start(&l, "");
	x_(&l, "INITRD    ", (uint32_t)p.ramdisk);
	x_(&l, " END ", (uint32_t)p.initrd_end);
	out(c, &l);
	say(c, "BOOTING WITH THE ENTRY'S OWN DEVICE TREE");
	DBG(show_args(c, o.tree));
	say(c, "JUMPING TO THE KERNEL FROM CUST");
#ifndef USERDEBUG
	pause_for(3 * c->hz);		/* eng: time to read or photograph the log */
#endif
	icache_back(c->sctlr);
	enter_kernel(p.kernel, o.tree);
	return;				/* only reached in the PC test */
fail:
	say(c, why);
	log_fallback(c, bi, why);
#ifdef USERDEBUG
	log_show("Couldn't start", ui_name(c->pick), why);
#endif
	say(c, "BOOTING THE MAIN ROM IN 20 S");
#ifdef USERDEBUG
	/* a failure already shows the reason in its card */
	ui_text(0, 2140, "Starting Main ROM in 20 s", 3, UI_MUTED, UI_BG);
#endif
	pause_for(20 * c->hz);
}

/* Address of the observer channel for a PMIC peripheral, or 0. */
static uint64_t spmi_channel(uint32_t ppid)
{
	uint32_t ver = rd32(SPMI_CORE);
	if (ver < 0x50000000u)		/* only v5 and v7 handled */
		return 0;
	int v7 = ver >= 0x70000000u;
	uint32_t count = rd32(SPMI_CORE + 4) & 0x7ff;
	int apid = -1;

	if (count > (v7 ? 1024u : 512u))
		return 0;
	for (uint32_t i = 0; i < count; i++) {
		uint32_t map = rd32(SPMI_CORE + (v7 ? 0x2000 : 0x900) + 4 * i);
		if (!map || ((map >> 8) & 0xfff) != ppid)
			continue;
		uint64_t owner = v7 ? SPMI_CNFG + 4 * i : SPMI_CNFG + 0x700 + 4 * i;
		if (apid < 0 || (rd32(owner) & 7) == SPMI_EE)
			apid = i;
	}
	if (apid < 0)
		return 0;
	return SPMI_OBS + (v7 ? 0x8000 * SPMI_EE + 0x20 * apid
			      : 0x10000 * SPMI_EE + 0x80 * apid);
}

/* Read n (1 to 4) bytes of a peripheral from reg on. -1 if that fails. */
static int spmi_read(uint64_t ch, uint32_t reg, uint32_t n, uint64_t hz, uint32_t *v)
{
	wr32(ch + 0x00, (SPMI_READ << 27) | (reg << 4) | (n - 1));
	uint64_t end = ticks() + hz / 1000;
	do {
		uint32_t s = rd32(ch + 0x08);
		if (s & 1) {
			*v = rd32(ch + 0x18);
			return (s & 0xe) ? -1 : 0;
		}
	} while (ticks() < end);
	return -1;
}

/* Real-time status of a peripheral (same register in each), or -1 if the read fails. */
static int spmi_status(uint64_t ch, uint64_t hz)
{
	uint32_t v;

	return spmi_read(ch, PON_RT_STS, 1, hz, &v) ? -1 : (int)(v & 0xff);
}

/*
 * "Boot once". tools/boot_once.sh writes /multiboot/once and reboots:
 *	SKYONCE2 NAME FROM TO
 * FROM and TO are seconds of the PMIC's clock, which runs on through a reboot. The note counts only
 * between them (at most ONCE_SECS), so it dies by itself: the loader never writes to storage and
 * could not delete it. Anything odd, or a clock that cannot be read: the normal menu.
 */
#define ONCE_SECS	120

static int once_number(uint64_t *at, uint64_t end, uint32_t *v)
{
	uint64_t n = 0;
	int digits = 0;

	for (; *at < end && rd8(*at) >= '0' && rd8(*at) <= '9' && digits < 11; (*at)++, digits++)
		n = n * 10 + rd8(*at) - '0';
	*v = (uint32_t)n;
	return digits && n <= 0xffffffffu && *at < end && (rd8(*at) == ' ' || rd8(*at) == '\n') ? (*at)++, 1 : 0;
}

/* The entry to boot this one time, or -1. */
static int once_entry(struct ctx *c)
{
	struct node n;
	struct ln l;
	uint64_t d = c->buf + B_FILE, p = d + 9, ch = spmi_channel(RTC_PPID);
	uint32_t from, to, first, now;

	if (fs_find(c, &c->fs, "/multiboot/once", &n))
		return -1;
	if (n.size < 14 || n.size > 128 || file_block(c, &c->fs, &n, 0, d) || !starts(d, "SKYONCE2 ")) {
		say(c, "ONCE      BAD NOTE");
		return -1;
	}
	uint64_t name = p, end = d + n.size;
	while (p < end && rd8(p) != ' ')
		p++;
	uint32_t len = (uint32_t)(p++ - name);
	if (!once_number(&p, end, &from) || !once_number(&p, end, &to) || to < from || to - from > ONCE_SECS) {
		say(c, "ONCE      BAD NOTE");
		return -1;
	}
	/* twice: a byte could change while the four are read */
	if (!ch || spmi_read(ch, 0x48, 4, c->hz, &first) || spmi_read(ch, 0x48, 4, c->hz, &now) ||
	    now - first > 1) {
		say(c, "ONCE      CLOCK NOT READ");
		return -1;
	}
	start(&l, "ONCE      CLOCK ");
	d_(&l, now);
	s_(&l, now < from || now > to ? " NOT IN " : " IN ");
	d_(&l, from);
	s_(&l, " TO ");
	d_(&l, to);
	out(c, &l);
	if (now < from || now > to)
		return -1;
	for (int i = 0; i < c->cfg->n; i++) {
		const char *e = c->cfg->e[i].name;
		uint32_t k = 0;
		while (k < len && e[k] && rd8(name + k) == (uint8_t)e[k])
			k++;
		if (k == len && !e[k])
			return i;
	}
	say(c, "ONCE      NO SUCH ENTRY");
	return -1;
}

/*
 * A button counts when it is pressed and released within one second. A button
 * already down at the start, or held longer, is ignored.
 */
struct key { uint64_t since; int down, seen_up; };

static int tapped(struct key *k, int pressed, uint64_t now, uint64_t hz)
{
	int tap = 0;
	if (!pressed) {
		tap = k->down && now - k->since < hz;
		k->down = 0;
		k->seen_up = 1;
	} else if (k->seen_up && !k->down) {
		k->down = 1;
		k->since = now;
	}
	return tap;
}

/* What is selected, and for a cust entry whether it can be booted. */
static void show_menu(struct ctx *c, const struct boot_info *bi, uint32_t line, int sel, int buttons)
{
	struct ln l;
	(void)buttons;

	if (!c->cfg) {
		text(line, "NO boot.cfg: MAIN ROM AFTER THE COUNTDOWN");
		text(line + 1, "");
		ui_menu(0, 0, 0, 0);
		return;
	}
	const struct entry *e = &c->cfg->e[sel];
	start(&l, c->cfg->direct ? "DIRECT: " : "ASK: ");
	s_(&l, e->name);
	s_(&l, c->cfg->direct ? "   VOL UP = MAIN ROM" : "   VOLDN=NEXT POWER=BOOT VOLUP=MAIN");
	text(line, l.b);
	start(&l, "  MAIN ROM");
	const char *cannot = 0;
	if (e->files) {
		struct plan p;
		c->pick = e;
		const char *why = make_plan(c, bi, &p);
		cannot = why;
		start(&l, why ? "  CUST BOOT NOT POSSIBLE: " : "  FROM CUST, ");
		if (why) {
			s_(&l, why);
		} else {
			x_(&l, "KERNEL ", (uint32_t)p.kernel);
			x_(&l, " RAMDISK ", (uint32_t)p.ramdisk);
		}
	}
	text(line + 1, l.b);
	(void)cannot;
	ui_menu(c->cfg, sel, cannot, buttons);
}

static void loader_main(uint64_t fdt, uint64_t sctlr)
{
	uint64_t hz = tick_hz();
	uint64_t ch = spmi_channel(PON_PPID);
	struct key up, down, power;
	struct ctx c;
	struct boot_info bi;
	struct ln l;

	up.down = up.seen_up = down.down = down.seen_up = 0;
	power.down = power.seen_up = 0;
	c.hz = hz;
	c.slot = 0;
	c.buf = (dma_base() + 0xfff) & ~0xfffULL;
	c.line = c.sense = 0;
	c.dead = 0;
	c.pick = 0;
	c.cfg = 0;
	c.logo = 0;
	c.sctlr = sctlr;
	paint(ch ? GREEN : YELLOW);
	clear_screen();
	DBG(ui_debug("Sky Loader " BUILD " debug"));
	UI(log_clear());
	uint64_t begin = ticks();
	say(&c, "SKY LOADER " BUILD);
#ifdef DEVICE_MARK
	say(&c, DEVICE_MARK);
#endif
	uint32_t summary = c.line++, tap = c.line++, menu = c.line;
	c.line += 2;
	text(summary, "CHECKING ...");
	text(tap, "LAST TAP  NONE");
	start(&l, "");
	x_(&l, "EL ", cur_el());
	x_(&l, " SCTLR ", (uint32_t)sctlr);
	x_(&l, " X0 ", (uint32_t)fdt);
	x_(&l, " BUF ", (uint32_t)c.buf);
	out(&c, &l);
	start(&l, "");
	x_(&l, "SPMI VER  ", rd32(SPMI_CORE));
	out(&c, &l);
	dt_info(&c, fdt, &bi);
#ifdef CMDLINE_ONLY
	if (!normal_boot(&bi)) {	/* never put the test ROM into recovery: it could wipe */
		say(&c, "NOT A NORMAL BOOT: STARTING WHAT WAS ASKED FOR");
		return;
	}
#else
	bootconfig(&c, &bi);
#endif
	int got = 0;
	if (overlaps(&c, fdt, 0x200000) || overlaps(&c, bi.initrd, bi.initrd_end - bi.initrd))
		say(&c, "BUFFERS OVERLAP DT OR RAMDISK");
	else
		got = storage(&c);

	start(&l, "LUN0 ");
	s_(&l, (got & 1) ? "OK" : "--");
	s_(&l, " CUST ");
	s_(&l, (got & 2) ? "OK" : "--");
	s_(&l, " EXT4 ");
	s_(&l, (got & 4) ? "OK" : "--");
	s_(&l, " CFG ");
	s_(&l, (got & 8) ? "OK" : "--");
	s_(&l, " IMAGES ");
	s_(&l, (got & 16) ? "OK" : "--");
	s_(&l, c.dead ? " TIMEOUT" : "");
	s_(&l, " ");
	d_(&l, (ticks() - begin) * 1000 / hz);
	s_(&l, " MS");
	text(summary, l.b);
	int sel = c.cfg ? c.cfg->def : 0;
	int once = c.cfg ? once_entry(&c) : -1;
	if (once >= 0) {		/* no menu, no countdown; Volume Up held: main ROM */
		if (c.cfg->e[once].files && !vol_up()) {
			c.pick = &c.cfg->e[once];
			boot_cust(&c, &bi);
		}
		return;
	}
	int direct = c.cfg && c.cfg->direct;
	/* 0 seconds = wait for a button */
	uint32_t secs = !c.cfg ? SECONDS : direct ? 3 : (uint32_t)c.cfg->timeout;
	if (!secs && !ch)
		secs = SECONDS;		/* Volume Down and Power cannot be read */
	UI(logo_save(&c, &bi));
	UI(ui_open("Select a ROM"));
	show_menu(&c, &bi, menu, sel, ch != 0);
#ifdef USERDEBUG
	if (!c.cfg) {		/* storage or boot.cfg failed */
		log_show("Something went wrong", "Main ROM", "NO USABLE boot.cfg");
		ui_menu(0, 0, 0, 0);
	}
#endif
#ifdef USERDEBUG
	if (c.cfg && secs) {
		start(&l, "Auto start: ");
		s_(&l, ui_name(&c.cfg->e[sel]));
		ui_status(l.b, UI_MUTED);
	}
#endif
	uint32_t left = secs ? SECONDS : 0;	/* waiting for a button: no bar */
	for (uint32_t i = 0; i < SECONDS; i++)
		block(i, left ? WHITE : BLACK);
	uint64_t start = ticks();
	uint64_t total = secs * hz;
	uint64_t next = start;
	int main_now = 0;
	while (!total || next < start + total) {
		while (ticks() < next)
			;
		next += hz / 100;	/* sample every 10 ms (debounce) */

		uint64_t now = ticks();
		while (total && left && (now - start) * SECONDS >= (SECONDS - left + 1) * total)
			block(--left, BLACK);
		if (tapped(&up, vol_up(), now, hz))
		{
			paint(RED);
			text(tap, "LAST TAP  VOL UP");
			main_now = 1;
			break;
		}
		if (!ch)
			continue;
		int sts = spmi_status(ch, hz);
		if (sts < 0) {
			ch = 0;
			paint(YELLOW);
			continue;
		}
		if (tapped(&down, (sts & RESIN_BIT) != 0, now, hz))
		{
			paint(BLUE);
			text(tap, "LAST TAP  VOL DOWN");
			if (c.cfg && !direct) {	/* next entry, stop the countdown */
				sel = (sel + 1) % c.cfg->n;
				total = 0;
				while (left)
					block(--left, BLACK);
				UI(ui_status("", UI_MUTED));
				show_menu(&c, &bi, menu, sel, 1);
			}
		}
		if (tapped(&power, (sts & KPDPWR_BIT) != 0, now, hz))
		{
			paint(WHITE);
			text(tap, "LAST TAP  POWER");
			if (c.cfg)
				break;		/* boot what is selected */
		}
	}
	while (left)		/* the loop ends just before the last second */
		block(--left, BLACK);
	UI(logo_show(&c));
	if (c.cfg && !main_now && c.cfg->e[sel].files) {
		c.pick = &c.cfg->e[sel];
		boot_cust(&c, &bi);
	}
}

void stub_main(uint64_t fdt)
{
	uint64_t sctlr = icache_on();

	loader_main(fdt, sctlr);
	icache_back(sctlr);
}
