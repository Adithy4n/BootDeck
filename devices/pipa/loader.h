/*
 * Xiaomi Pad 6, pipa (SM8250). Never use these on another chip.
 * Checked against the device tree of a pipa ROM (DTB 0 + the pipa overlay) and
 * pipa_utils (teto_bootloader), which runs on pipa. The owner reports pipa working (2027-01-01).
 */
#define DEVICE_MARK	"LOADER FOR PIPA"	/* flash_loader.sh and skytool look for this text */

#define PANEL_BASE	0x9c000000UL	/* cont_splash_region@9c000000 */
#define FB_W		1800
#define PANEL_H		2880
#define PANEL_PIXELS	(FB_W * PANEL_H)
/* the 1080 x 2340 layout is drawn in the middle of the panel */
#define FB_BASE		(PANEL_BASE + 4UL * ((PANEL_H - 2340) / 2 * FB_W + (FB_W - 1080) / 2))

#define UFS_BASE	0x01d84000UL	/* ufshc@1d84000 */
/* The ufshc node has no iommus: its addresses are physical. The SMMU is not touched. */
#define UFS_NO_SMMU

/* qcom,spmi@c440000: arbiter v5, qcom,ee = 0 */
#define SPMI_CNFG	0x0c40a000UL
#define SPMI_CORE	0x0c440000UL
#define SPMI_OBS	0x0e600000UL
#define SPMI_EE		0
#define SPMI_READ	13u			/* EXT_READ, as the reference does */

#define PON_PPID	0x008			/* PM8150 qcom,power-on@800 */
#define PON_RT_STS	0x10
#define KPDPWR_BIT	(1u << 0)		/* Power, 1 = pressed */
#define RESIN_BIT	(1u << 1)		/* Volume Down, 1 = pressed */
#define RTC_PPID	0x060			/* clock: PM8150 rtc@6000, qcom,pm8941-rtc. Only read */
#define VOL_UP_PPID	0x0c5			/* PM8150 GPIO 6: bit 0 low = pressed */

/* pipa's bootloader and ROMs (kernel 4.19 and 6.12) use v3: cmdline only, no bootconfig */
#define BOOT_VER	3
#define CMDLINE_ONLY
#define KERNEL_419				/* text offset 0x80000, and no EFI header in front */
#define NO_DT_FSTAB
/* on sky this is a bootconfig key, which skytool strips */
#define DROP_WORD	"androidboot.init_fatal_reboot_target="
