# rom-info
. tests/lib.sh
fx tools
"$SKYTOOL" rom-info $t/tools/boot_info.img > $t/info
grep -qx 'android=15' $t/info; grep -qx 'patch=2026-03' $t/info
echo "tools: ok"
