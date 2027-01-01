# Abandoned (B21): reuse of the main ROM's device tree and settings

Not built, not tested, not used. Kept for reference.

| File | Was |
|---|---|
| loader_abl_tree.c | loader/stub.c, loader/merge.c: booting with ABL's tree, main ROM's full cmdline, IDs and hardware values |
| rom_dtb_tree_abl.py | tools/rom_dtb.py: "tree abl", "kernel same/other" |
| tools/own_dtb.sh, tests/test_own_dtb.sh | tree made with the main ROM's indexes; "undo" back to ABL's tree |
| loader_boot_once.c, tools/boot_once.sh, app_boot_once.txt, boot_once.md, tests/*boot_once* | one-time boot of the test ROM from a note in RAM (app button, loader B20) |
| flashing_old.md, kernel66_old.md | the matching instructions |
| python/ | every Python script, replaced by skytool. Nothing runs them, and they will not run from here without being put back |
| python/tests/, python/compare/, python/release/ | the Python tests, the Rust-against-Python comparisons, the old release patchers |
| python/fixtures-generator/ | made tests/fixtures.tar.gz |
| termux/, tests/test_deb.sh | the Termux package (deb), its workflow and its test |
| permissive/ | `skytool permissive` and `vendor-log`: a ROM made SELinux permissive, or its own policy file edited. Replaced by `skytool boot-log` |
| weaver.patch | optional Weaver protection written for the Python scripts; needs a skytool port (docs/PORTING.md) |
