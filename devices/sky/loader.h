/* Xiaomi sky (SM4450). Never use these on another chip. */
#define FB_BASE		0xb8000000UL	/* splash region in the sky device tree */
/* the screen: 1080 x 2460, drawn 1:1 (loader/device.h explains UI_NUM and UI_DEN) */
#define FB_W		1080
#define FB_H		2460
#define UI_NUM		1
#define UI_DEN		1

/* UFS controller (ufshc@1d84000 in ravelin.dtsi). */
#define UFS_BASE	0x01d84000UL
/* apps_smmu@15000000 and the UFS stream ID, from the device tree. Only read. */
#define SMMU_BASE	0x15000000UL
#define UFS_SID		0x580
#define VOL_UP_IN	0x0F135004UL		/* bit 0 low = pressed */

/* from ravelin.dtsi: spmi@c42d000, qcom,ee = 0, bus 0 */
#define SPMI_CNFG	0x0c42d000UL
#define SPMI_CORE	0x0c400000UL
#define SPMI_OBS	0x0c440000UL
#define SPMI_EE		0
#define SPMI_READ	1u			/* EXT_READL */

#define PON_PPID	0x013			/* SID 0, peripheral 0x13 */
#define PON_RT_STS	0x10
#define RESIN_BIT	(1u << 6)		/* Volume Down, 1 = pressed */
#define KPDPWR_BIT	(1u << 7)		/* Power, 1 = pressed */

/* clock: pmk8350 rtc@6100, qcom,pmk8350-rtc (read at 0x6148 in Linux' rtc-pm8xxx.c). Only read. */
#define RTC_PPID	0x061

#define BOOT_VER	4			/* boot and vendor_boot header, with bootconfig */
#define COPY_ABL_HW				/* the driver settings in merge.c */
