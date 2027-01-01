/*
 * Not built. From loader/stub.c, boot_cust(), removed in v0.3 (owner, 2027-01-01): after a ROM was picked the
 * loader waited 2 s, and Volume Up in that time, or held at the jump, started the main ROM instead.
 * Now the phone's logo comes back at once and the picked ROM starts. Volume Up still works in the menu.
 */
	why = "CANCELLED (VOL UP)";
	/* the choice was already made in the menu. One-time boot: no wait, but Volume Up still counts */
	for (uint32_t s = c->once ? 0 : 2; s; s--) {
		start(&l, "BOOTING IN ");
		d_(&l, s);
		s_(&l, " S.  VOL UP = CANCEL");
		text(count, l.b);
#ifdef USERDEBUG
		start(&l, "Starting in ");
		d_(&l, s);
		s_(&l, " s. Volume up: cancel");
		ui_status(l.b, UI_TEXT);
#endif
		for (uint64_t end = ticks() + c->hz; ticks() < end;)
			if (vol_up()) {
				cancelled = 1;
				goto fail;
			}
	}
	if (vol_up()) {
		cancelled = 1;
		goto fail;
	}
