# Old 6.6 notes

## Own tree for 6.6 images
`bash tools/own_dtb.sh other N M` (N, M from `prepare_dtb.py ... --list` on the 6.6 images) writes
rom.dtb and `kernel other`. It does not make 6.6 safe to boot: T7 comes first.

## What the loader does with `kernel other`
Copies ABL's model, compatible, msm-id, board-id, bootargs, seeds, initrd, serial aliases, memory,
ddr-regions, hypervisor and project-info. It adds the test vendor_boot's cmdline and bootconfig.
It does not copy the qcom_scm, watchdog, timer or display values (`kernel same` does). These sources
have the qcom_scm, qcom,wdt@17410000 and timer nodes; the display node is not in them.
It refuses the tree unless it reserves every no-map region that ABL's tree has. Whether these sources
do has not been checked: the loader reports the first missing address on screen.

