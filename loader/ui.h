/*
 * Screen drawing. -DUSERDEBUG, what goes on a phone: only the ROM menu; the log appears if something fails.
 * Without it (the PC tests): every diagnostic line in a panel below.
 * Places and sizes are in layout units (UI_W x UI_H); PX() in device.h turns them into pixels.
 * No .data or .bss and no pointer tables: the stub runs wherever it is put.
 */
#include "font_ui.h"

#define UI_BG		BLACK		/* stands for the background, a slow gradient on the ROM menu */
#define UI_CARD		0xff1e1d27u
#define UI_TEXT		WHITE
#define UI_EDGE		0xff393848u
#define UI_MUTED	0xffa5a4b8u
#define UI_MAIN		0xff8ab4ffu
#define UI_TEST		0xffc4a6ffu
#define UI_BAD		RED
#define UI_CARDS	452
#define UI_STATUS_Y	(UI_H - 374)
_Static_assert(UI_CARDS + CFG_MAX * 186 <= UI_STATUS_Y, "the cards reach the status line");

/* a of 256 parts ink on paper */
static uint32_t ui_mix(uint32_t ink, uint32_t paper, uint32_t a)
{
	uint32_t rb = ((ink & 0xff00ff) * a + (paper & 0xff00ff) * (256 - a)) >> 8 & 0xff00ff;
	uint32_t g = ((ink >> 8 & 0xff) * a + (paper >> 8 & 0xff) * (256 - a)) & 0xff00;

	return 0xff000000u | rb | g;
}

/* The colour at pixel row y: the background is not one colour. */
static uint32_t ui_at(uint32_t colour, uint32_t y)
{
#ifdef USERDEBUG
	if (colour == UI_BG)
		return y < PX(1024) ? ui_mix(0xff101014u, 0xff241c38u, y * UI_DEN / UI_NUM / 4) : 0xff101014u;
#else
	(void)y;
#endif
	return colour;
}

/* In panel pixels. */
static void ui_fill(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t colour)
{
	for (uint32_t j = y; j < y + h; j++) {
		uint32_t c = ui_at(colour, j);
		for (uint32_t i = x; i < x + w; i++)
			wr32(PIXEL(i, j), c);
	}
}

/* Both edges are converted, so neighbours meet without a gap. */
static void ui_rect(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t colour)
{
	ui_fill(PX(x), PX(y), PX(x + w) - PX(x), PX(y + h) - PX(y), colour);
}

/* A rectangle with round, smooth corners of radius r on something coloured `under`. */
static void ui_round(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t r, uint32_t colour, uint32_t under)
{
	w = PX(x + w) - PX(x);
	h = PX(y + h) - PX(y);
	x = PX(x);
	y = PX(y);
	r = PX(r);
	for (uint32_t j = 0; j < h; j++) {
		uint32_t row = j < r ? j : j >= h - r ? h - 1 - j : r;	/* rows from the nearer edge */
		if (row == r) {
			ui_fill(x, y + j, w, 1, colour);
			continue;
		}
		ui_fill(x + r, y + j, w - 2 * r, 1, colour);
		for (uint32_t i = 0; i < r; i++) {
			/* 16 points in the pixel: how many are inside the circle. Units of an eighth */
			uint32_t in = 0;
			for (uint32_t k = 0; k < 16; k++) {
				uint32_t dx = 8 * (r - i) - 1 - 2 * (k & 3), dy = 8 * (r - row) - 1 - 2 * (k >> 2);
				in += dx * dx + dy * dy <= 64 * r * r;
			}
			if (!in)	/* outside: what is there stays */
				continue;
			uint32_t c = ui_mix(ui_at(colour, y + j), ui_at(under, y + j), in * 16);
			wr32(PIXEL(x + i, y + j), c);
			wr32(PIXEL(x + w - 1 - i, y + j), c);
		}
	}
}

static void ui_box(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t r, uint32_t colour)
{
	ui_round(x, y, w, h, r, colour, UI_BG);
}

/* Coverage of one font pixel, 0 to 15. Outside the glyph: 0 */
static uint32_t ui_dot(uint32_t g, int x, int y)
{
	uint32_t w = font_adv[g];

	if (x < 0 || y < 0 || (uint32_t)x >= w || y >= FONT_H)
		return 0;
	uint32_t two = font_px[font_at[g] + (uint32_t)y * ((w + 1) / 2) + (uint32_t)x / 2];
	return x & 1 ? two & 15 : two >> 4;
}

static uint32_t ui_glyph(char c)
{
	return (unsigned char)c < 0x20 || (unsigned char)c > 0x7e ? '?' - 0x20 : (unsigned char)c - 0x20u;
}

/* Text, 16 * scale units high. x = 0 centres it. What does not fit is left out. */
static void ui_text(uint32_t x, uint32_t y, const char *str, uint32_t scale,
		    uint32_t ink, uint32_t paper)
{
	uint32_t high = PX(16 * scale), wide = 0, n = 0;

	for (; str[n]; n++) {
		uint32_t adv = font_adv[ui_glyph(str[n])] * high / FONT_H;
		if (wide + adv > PX(UI_W - (x ? x + 24 : 96)))
			break;
		wide += adv;
	}
	x = x ? PX(x) : (FB_W - wide) / 2;
	y = PX(y);
	for (uint32_t k = 0; k < n; k++) {
		uint32_t g = ui_glyph(str[k]), adv = font_adv[g] * high / FONT_H;
		for (uint32_t j = 0; j < high; j++) {
			uint32_t back = ui_at(paper, y + j);
			/* the place in the font, in 1/256 pixels */
			int v = (int)((2 * j + 1) * FONT_H * 128 / high) - 128, fy = v & 255;
			for (uint32_t i = 0; i < adv; i++) {
				int u = (int)((2 * i + 1) * FONT_H * 128 / high) - 128, fx = u & 255;
				int px = u >> 8, py = v >> 8;
				uint32_t top = ui_dot(g, px, py) * (256 - fx) + ui_dot(g, px + 1, py) * fx;
				uint32_t low = ui_dot(g, px, py + 1) * (256 - fx) + ui_dot(g, px + 1, py + 1) * fx;
				int a = (int)((top * (256 - fy) + low * fy) / 3840);	/* 0 to 256 */
				if (high > FONT_H)	/* enlarged: keep the edges sharp */
					a = (a - 128) * (int)high / FONT_H + 128;
				wr32(PIXEL(x + i, y + j), a <= 0 ? back : ui_mix(ink, back, a > 256 ? 256 : (uint32_t)a));
			}
		}
		x += adv;
	}
}

#ifdef USERDEBUG
/* The one line near the bottom. */
static void ui_status(const char *s, uint32_t colour)
{
	ui_rect(0, UI_STATUS_Y, UI_W, 64, UI_BG);
	ui_text(0, UI_STATUS_Y, s, 3, colour, UI_BG);
}

static void ui_open(const char *title)
{
	ui_rect(0, 0, UI_W, UI_H, UI_BG);
	ui_round(60, 190, 56, 56, 18, UI_TEST, UI_BG);		/* two stacked decks */
	ui_round(74, 206, 28, 9, 4, 0xff241c38u, UI_TEST);
	ui_round(74, 222, 28, 9, 4, 0xff241c38u, UI_TEST);
	ui_text(136, 192, "BootDeck", 3, UI_TEST, UI_BG);
	ui_text(56, 282, title, 6, UI_TEXT, UI_BG);
	/* status.sh finds the installed loader by this text */
#ifdef DEVICE_MARK
	ui_text(0, UI_H - 58, "SKY LOADER " BUILD "  " DEVICE_MARK, 2, UI_MUTED, UI_BG);
#else
	ui_text(0, UI_H - 58, "SKY LOADER " BUILD, 2, UI_MUTED, UI_BG);
#endif
}

#endif

/* What the screen calls an entry: its title. The first ROM had the title "rom" before there were titles. */
static const char *ui_name(const struct entry *e)
{
	if (!e->files)
		return "Main ROM";
	const char *t = e->image_set;

	return t[0] == 'r' && t[1] == 'o' && t[2] == 'm' && !t[3] ? "Dualbooted ROM" : t;
}

#ifdef USERDEBUG
/* A numbered row: name, and under it what it is or why it cannot start. The selected one has a coloured frame. */
static void ui_card(uint32_t i, uint32_t n, const struct entry *e, int selected, const char *note)
{
	uint32_t accent = e->files ? UI_TEST : UI_MAIN;
	uint32_t x = 48, y = UI_CARDS + i * 186, w = UI_W - 96, h = 164;
	uint32_t fill = selected ? ui_mix(accent, UI_CARD, 52) : UI_CARD;
	uint32_t dot = selected ? accent : UI_EDGE;
	char num[2] = { (char)('1' + i), 0 };

	(void)n;
	ui_box(x, y, w, h, 44, selected ? accent : UI_EDGE);
	ui_round(x + (selected ? 5 : 2), y + (selected ? 5 : 2), w - (selected ? 10 : 4), h - (selected ? 10 : 4),
		 selected ? 39 : 42, fill, selected ? accent : UI_EDGE);
	ui_round(x + 34, y + 38, 88, 88, 44, dot, fill);
	ui_text(x + 34 + (88 - font_adv['1' + i - 0x20]) / 2, y + 38 + 12, num, 4, selected ? 0xff18141fu : UI_TEXT, dot);
	ui_text(x + 156, y + 28, ui_name(e), 4, UI_TEXT, fill);
	ui_text(x + 156, y + 98, note ? note : e->files ? "Dualbooted, with its own data" : "Your phone's own system", 2,
		note ? UI_BAD : UI_MUTED, fill);
	/* a ring at the right, filled when selected */
	ui_round(x + w - 88, y + 60, 44, 44, 22, selected ? accent : UI_EDGE, fill);
	ui_round(x + w - 83, y + 65, 34, 34, 17, fill, selected ? accent : UI_EDGE);
	if (selected)
		ui_round(x + w - 77, y + 71, 22, 22, 11, accent, fill);

}

/* What one button does. main: the one that starts the selected ROM. */
static void ui_key(uint32_t i, const char *key, const char *does, int main)
{
	uint32_t w = (UI_W - 144) / 3, x = 48 + i * (w + 24), y = UI_H - 250, fill = main ? UI_TEST : UI_CARD;

	ui_box(x, y, w, 152, 44, fill);
	ui_text(x + 34, y + 24, key, 2, main ? 0xff3b2d5cu : UI_MUTED, fill);
	ui_text(x + 34, y + 70, does, 3, main ? 0xff18141fu : UI_TEXT, fill);
}
#else
static void ui_card(uint32_t i, uint32_t n, const struct entry *e, int selected, const char *note)
{
	uint32_t accent = e->files ? UI_TEST : UI_MAIN;
	uint32_t fill = selected ? accent : UI_CARD;
	uint32_t ink = selected ? UI_BG : UI_TEXT;
	/* side by side, so the log keeps its height */
	uint32_t w = (UI_W - 104) / n - 16, x = 60 + i * (w + 16), y = 340, h = 120;
	const char *name = ui_name(e);

	(void)note;		/* the log says why */
	ui_box(x, y, w, h, 32, fill);
	ui_box(x + 32, y + h / 2 - 28, 16, 56, 8, selected ? UI_BG : accent);
	if (n <= 2)
		ui_text(x + 76, y + 36, name, 3, ink, fill);
	else
		ui_text(x + 56, y + 44, name, 2, ink, fill);
}
#endif

/* note: why the selected entry cannot start, or 0. buttons: Power and Volume Down can be read. */
static void ui_menu(const struct cfg *cfg, int sel, const char *note, int buttons)
{
	if (!cfg) {
#ifdef USERDEBUG
		ui_status("No boot.cfg. Main ROM will start.", UI_BAD);
#endif
		return;
	}
	for (int i = 0; i < cfg->n; i++)
		ui_card(i, cfg->n, &cfg->e[i], i == sel, i == sel ? note : 0);
#ifdef USERDEBUG
	ui_key(0, "VOLUME UP", "Main ROM", 0);
	if (!cfg->direct && buttons) {
		ui_key(1, "VOLUME DOWN", "Next", 0);
		ui_key(2, "POWER", "Select", 1);
	}
#else
	ui_text(0, UI_HINT, !cfg->direct && buttons ? "Volume down: next   Power: start" : "Volume up: Main ROM",
		3, UI_MUTED, UI_BG);
#endif
}

#ifndef USERDEBUG
/* Header and the empty log panel. */
static void ui_debug(const char *title)
{
	ui_text(0, 228, title, 4, UI_TEXT, UI_BG);
	ui_box(16, TEXT_TOP - 24, UI_W - 32, LINES * LINE_H + 48, 32, UI_CARD);
}
#endif

static int ui_has(const char *s, const char *word)
{
	for (; *s; s++) {
		uint32_t i = 0;
		while (word[i] && s[i] == word[i])
			i++;
		if (!word[i])
			return 1;
	}
	return 0;
}

/* Log colour: red for trouble, green for good news, so a photo reads at a glance. */
static uint32_t ui_ink(const char *s)
{
	if (ui_has(s, "FAIL") || ui_has(s, "NOT ") || ui_has(s, "DIFFERENT") || ui_has(s, "TIMEOUT") ||
	    ui_has(s, "MISSING") || ui_has(s, "WRONG") || ui_has(s, " BAD") ||
	    ui_has(s, "UNREADABLE") || ui_has(s, "CANNOT") || ui_has(s, "CANCEL)") || ui_has(s, " --"))
		return UI_BAD;
	if (ui_has(s, " OK") || ui_has(s, "SAME") || ui_has(s, "LOADED"))
		return GREEN;
	return UI_TEXT;
}

#ifdef USERDEBUG
/* Is this kept line worth showing on the failure screen? */
static int ui_is_error(const char *s)
{
	if (s[0] == 'R' && s[1] == 'E' && s[2] == 'A')	/* whether the reason was saved */
		return 0;
	return ui_ink(s) == UI_BAD || ui_has(s, "NO ANSWER") || ui_has(s, " ST ") ||
		ui_has(s, "PARSE ERROR") || ui_has(s, "OVERLAP");
}

/* Large text broken at spaces, three lines at most. */
static void ui_wrap(uint32_t x, uint32_t y, const char *s, uint32_t colour)
{
	for (uint32_t row = 0; row < 3 && *s; row++) {
		char part[29];
		uint32_t n = 0, cut;
		while (n < 28 && s[n])
			n++;
		cut = n;
		if (s[n]) {
			while (cut && s[cut] != ' ')
				cut--;
			if (!cut)
				cut = n;
		}
		for (uint32_t i = 0; i < cut; i++)
			part[i] = s[i];
		part[cut] = 0;
		ui_text(x, y + row * 80, part, 4, colour, UI_CARD);
		s += cut;
		while (*s == ' ')
			s++;
	}
}
#endif
