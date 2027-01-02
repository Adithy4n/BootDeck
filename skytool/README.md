# skytool

All the tools, in one Rust program. Build: `cargo build --release` in this folder (Rust 1.101).

| Command | Does |
|---|---|
| `patch-boot`, `fit-boot`, `unloader` | the loader in boot.img |
| `patch-ramdisk`, `change-init`, `check`, `ramdisk-has`, `strip-bootconfig` | the test ROM's boot files |
| `rom-dtb`, `trim-dt`, `prepare-dtb`, `collect-dt` | device trees |
| `sky-rip`, `rip`, `make-super`, `vendor-fix`, `prop-guard`, `kernel-flash`, `pick-init`, `build-id` | installing a ROM or kernel |
| `dm`, `boot-log` | logging the ROM's boots |
| `sums`, `sum1mb`, `rom-info`, `vbinfo`, `rom-fstab`, `sky-fstab` | reading and checking images |
| `cfg`, `clean-log` | boot.cfg (list, menu time and default, rename), and logs without personal data |
| `patch-init` | patches AOSP first-stage init (build time) |

The loaders (`devices/NAME/stub.bin`) are compiled into `patch-boot`: rebuild skytool after rebuilding the stub.
`prepare-dtb` runs from the repo root (or set SKY_REPO) and needs a C compiler.

Tests: `cargo test` (src/*_tests.rs: kernel-flash parsing and images, sky-rip manifest and sizes, fit-boot layouts, dm messages) and
`sh tests/run.sh`. They compare with fixed outputs in tests/fixtures.tar.gz, made by the last Python tools.
No test covers a whole `kernel-flash` or `sky-rip` install, or `dm` against a real kernel.
