# Sourced by the other scripts: which dualbooted ROM they work on. SKY_ROM=NAME, default rom.
# rom = its entry in boot.cfg and its folder in /data/gsi/test; romdir = its folder in /roms on cust.
# skytool (src/rom.rs) has the same rule.
rom=${SKY_ROM:-rom}
case $rom in main|test1|*[!abcdefghijklmnopqrstuvwxyz0123456789_]*) echo "STOP: bad ROM name: $rom"; exit 1 ;; esac
[ ${#rom} -le 32 ] || { echo "STOP: the ROM name is too long"; exit 1; }
if [ "$rom" = rom ]; then romdir=test1; else romdir=$rom; fi     # the first ROM keeps its old folder
export SKY_ROM="$rom"
# MiB of a ROM's userdata when it is made (Format, first install): 8 to 64 GiB. An image never grows by itself
data_mib=${SKY_DATA_MIB:-8192}
case $data_mib in *[!0-9]*|0*|'') echo "STOP: bad SKY_DATA_MIB"; exit 1 ;; esac
[ ${#data_mib} -le 5 ] && [ "$data_mib" -ge 8192 ] && [ "$data_mib" -le 65536 ] || { echo "STOP: the data size must be 8 to 64 GiB"; exit 1; }
# right_imgtool IMGTOOL: an imgtool from before there were several ROMs would change the first one
right_imgtool() {
    [ "$rom" = rom ] || [ "$("$1" which 2>/dev/null)" = "test/$rom" ] || { echo "STOP: this imgtool is too old for more than one ROM"; exit 1; }
}
