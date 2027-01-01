/* Abandoned: from tests/test_stub.c. Not built. */
/* "Boot the test ROM once": the note in RAM, not the file, is what counts. */
#define ONCE_AT	0xc3000000u
#define ONCE_SIZE	0x200000u
static const char NOTE[] = "SKY-ONCE:0123456789abcdef0123456789abcdef";

static void once_image(const char *dir, const char *name)
{
	char path[512];
	snprintf(path, sizeof path, "%s/cust_once_%s.img", dir, name);
	fclose(cust);
	cust = fopen(path, "rb");
	assert(cust);
}

static void once_run(const uint8_t *tree)
{
	memcpy(dtb, tree, sizeof dtb);
	screen[0] = 0; jumped = 0;
	run(0x70000000u, 0, 0, 0, 0, 0, 0);
}

static void once_tests(const char *dir, const uint8_t *tree)
{
	uint8_t *ram = at(ONCE_AT, ONCE_SIZE);
	size_t len = sizeof NOTE - 1;
	/* start, odd offsets, last word, last possible place */
	const uint32_t spots[] = { 0, 101, 4098, 70003, ONCE_SIZE - len };

	once_image(dir, "good");
	memset(win, 0, sizeof win);
	once_run(tree);
	has("ONE TIME  NO NOTE IN RAM"); assert(!jumped);
	for (unsigned i = 0; i < sizeof spots / sizeof *spots; i++)
		memcpy(ram + spots[i], NOTE, len);
	memcpy(ram + 500, NOTE, len - 1);	/* a cut note is not a note */
	ram[500 + len - 1] = 'x';
	once_run(tree);
	has("NOTE ERASED"); has("DIRECT: rom"); assert(jumped == 0xc0200000u);
	for (uint32_t i = 0; i + len <= ONCE_SIZE; i++)
		assert(memcmp(ram + i, NOTE, len));
	assert(!memcmp(ram + 500, NOTE, len - 1));
	once_run(tree);				/* the next boot: main ROM */
	has("NO NOTE IN RAM"); has("ASK: main"); assert(!jumped);

	memcpy(ram + 64, NOTE, len);		/* Volume Up: main ROM, note used up */
	memcpy(dtb, tree, sizeof dtb); screen[0] = 0; jumped = 0;
	assert(run(0x70000000u, 2000, 2200, 0, 0, 0, 0) == RED);
	assert(!jumped && !ram[64]);
	once_run(tree);
	assert(!jumped);

	/* one note only, each on its own: every position in a word */
	for (uint32_t off = 1000; off < 1004; off++) {
		memcpy(ram + off, NOTE, len);
		once_run(tree);
		assert(jumped && !ram[off]);
	}

	/* a file that is wrong, or points somewhere it may not: nothing is read */
	static const char *const bad[][2] = {
		{ "badhex", "FILE BAD" }, { "short", "FILE BAD" }, { "magic", "FILE BAD" },
		{ "huge", "WINDOW REFUSED" }, { "outside", "WINDOW REFUSED" },
		{ "reserved", "WINDOW REFUSED" }, { "unaligned", "WINDOW REFUSED" },
		{ "wrap", "WINDOW REFUSED" },
	};
	for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; i++) {
		once_image(dir, bad[i][0]);
		memcpy(ram + 64, NOTE, len);
		once_run(tree);
		has(bad[i][1]);
		assert(!jumped && !memcmp(ram + 64, NOTE, len));
	}
	memset(win, 0, sizeof win);
	char path[512];
	snprintf(path, sizeof path, "%s/cust.img", dir);
	fclose(cust); cust = fopen(path, "rb"); assert(cust);
	once_run(tree);				/* no file: not a word about it */
	assert(!strstr(screen, "ONE TIME"));
}
