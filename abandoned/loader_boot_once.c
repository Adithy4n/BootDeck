/* Abandoned (B21): one-time boot of the test ROM from a note in RAM. Not built.
 * From loader/stub.c; the second part was in stub_main. Also used bi->ramoops (dt_info). */
/*
 * "Boot the test ROM once". The app (tools/boot_once.sh) writes
 *	SKYONCE1 <RAM address> <size> <32 hex digits>
 * to /multiboot/once on cust, puts "SKY-ONCE:<digits>" into that RAM window (the
 * kernel's ramoops area) and reboots warm. The note in RAM is what counts and it
 * is erased here, so the file is dead after one boot and storage is never
 * written. A cold boot loses the RAM: the main ROM boots as always.
 */
#define ONCE_MAX	0x400000u
#define ONCE_TAG	"SKY-ONCE:"
#define ONCE_LEN	(9 + 32)

static int once_number(uint64_t *at, uint64_t *v)
{
	int digits = 0;

	for (*v = 0; rd8(*at) >= '0' && rd8(*at) <= '9' && digits < 12; (*at)++, digits++)
		*v = *v * 10 + rd8(*at) - '0';
	return digits && rd8((*at)++) == ' ';
}

/* The window must be plain RAM: reading a protected carveout would reset the phone. */
static int once_window_ok(const struct ctx *c, const struct boot_info *bi, uint64_t a, uint64_t n)
{
	int inside = 0;

	if ((a & 7) || (n & 7) || n < 64 || n > ONCE_MAX || !in_ram(a) || bi->full)
		return 0;
	for (uint32_t i = 0; i < bi->nram; i++)
		inside |= a >= bi->ram[i].from && a + n <= bi->ram[i].to;
	if (!inside || overlaps(c, a, n) || (a < bi->fdt + bi->fdt_size && a + n > bi->fdt) ||
	    (a < bi->initrd_end && a + n > bi->initrd))
		return 0;
	if (a >= bi->ramoops.from && a + n <= bi->ramoops.to)
		return 1;
	for (uint32_t i = 0; i < bi->nresv; i++)
		if (a < bi->resv[i].to && a + n > bi->resv[i].from)
			return 0;
	return 1;
}

/* 1 if the note was in RAM; every copy of it is erased. */
static int once_boot(struct ctx *c, const struct boot_info *bi)
{
	struct node n;
	uint64_t d = c->buf + B_FILE, p = d + 9, a, size;
	char note[ONCE_LEN];
	uint32_t found = 0;

	if (fs_find(c, &c->fs, "/multiboot/once", &n))
		return 0;		/* never used: say nothing */
	if (n.size < 9 + 4 + 32 || n.size > 128 || file_block(c, &c->fs, &n, 0, d) ||
	    !starts(d, "SKYONCE1 ") || !once_number(&p, &a) || !once_number(&p, &size) ||
	    p + 32 > d + n.size) {
		say(c, "ONE TIME  FILE BAD");
		return 0;
	}
	for (int i = 0; i < 9; i++)
		note[i] = ONCE_TAG[i];
	for (int i = 0; i < 32; i++) {
		uint8_t h = rd8(p + i);
		if (!((h >= '0' && h <= '9') || (h >= 'a' && h <= 'f'))) {
			say(c, "ONE TIME  FILE BAD");
			return 0;
		}
		note[9 + i] = (char)h;
	}
	if (!once_window_ok(c, bi, a, size)) {
		say(c, "ONE TIME  RAM WINDOW REFUSED");
		return 0;
	}
	trying(c, "ONE TIME ...");
	/* aligned words only: with the MMU off anything else faults */
	for (uint64_t w = a; w < a + size; w += 4) {
		uint32_t v = rd32(w);
		for (uint32_t b = 0; b < 4; b++) {
			uint64_t at = w + b;
			uint32_t k = 1;
			if (((v >> (8 * b)) & 0xff) != 'S' || at + ONCE_LEN > a + size)
				continue;
			while (k < ONCE_LEN && rd8(at + k) == (uint8_t)note[k])
				k++;
			if (k < ONCE_LEN)
				continue;
			for (k = 0; k < ONCE_LEN; k++)
				wr8(at + k, 0);
			found++;
		}
	}
	barrier();
	say(c, found ? "ONE TIME  BOOT THE TEST ROM, NOTE ERASED" : "ONE TIME  NO NOTE IN RAM");
	return found != 0;
}

#if 0 /* stub_main */
	if (c.cfg && once_boot(&c, &bi))
		for (int i = c.cfg->n - 1; i >= 0; i--)
			if (c.cfg->e[i].files) {	/* the first files entry, this boot only */
				sel = i;
				((struct cfg *)c.cfg)->direct = 1;
			}
#endif
