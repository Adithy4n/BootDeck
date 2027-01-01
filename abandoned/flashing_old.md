# Steps that used ABL's / the main ROM's tree. Do not follow them.

## B17: a ROM's own device tree
Save loader/patch_boot.py from this repo (built with Ubuntu clang 18), or the workflow's, to Downloads as
patch_boot_b17.py. Unpatched boot.img in ~. Save tools/flash_loader.sh to Downloads too, then:

    bash ~/storage/downloads/flash_loader.sh B17

The patched image is built in Termux's $TMPDIR and removed after FLASH OK. The slot is backed up once to
Download/boot_before_b17.img. If the check after writing fails, that backup is written back.
Reboot only after FLASH OK. On RESTORE FAILED do not reboot. The script has been run only against fake
partitions on a PC.

Then `getprop ro.boot.sky_loader` shows the entry name after a boot from cust.

First test with the stock copies already in cust, so only the tree path is new. In the unzipped repo
(`pkg install python clang`):

    cat > ~/dtb.sh <<'END'
    set -e
    h=/data/data/com.termux/files/home
    mkdir -p /mnt/cust
    mount -t ext4 /dev/block/by-name/cust /mnt/cust
    trap 'cd /; umount /mnt/cust' EXIT
    d=/mnt/cust/roms/test1
    c=/mnt/cust/multiboot/boot.cfg
    drop() { sed -i '/^ *sum_dtb /d; /^ *dtb /d' $c; }
    case "$1" in
    get) cp $d/vendor_boot.img $h/t_vb.img; cp $d/dtbo.img $h/t_dtbo.img; chmod 644 $h/t_vb.img $h/t_dtbo.img ;;
    put) cp -n $c $c.before_dtb
         cp $h/rom.dtb $d/rom.dtb; sync; cmp $h/rom.dtb $d/rom.dtb
         drop; [ -z "$(tail -c1 $c)" ] || echo >> $c
         cat $h/dtb.cfg >> $c; sync; cat $c ;;
    undo) drop; sync; cat $c ;;
    esac
    END
    su -c "sh $HOME/dtb.sh get" &&
    n=$(su -c "cat /proc/bootconfig" | grep -a 'androidboot.dtb_idx' | tr -cd 0-9) &&
    m=$(su -c "cat /proc/bootconfig" | grep -a 'androidboot.dtbo_idx' | tr -cd 0-9) &&
    { python tools/prepare_dtb.py ~/t_vb.img ~/t_dtbo.img --dtb $n --dtbo $m -o ~/rom.dtb > ~/prep.txt ||
      python tools/prepare_dtb.py ~/t_vb.img ~/t_dtbo.img --dtb 0 --dtbo 0 -o ~/rom.dtb > ~/prep.txt; } &&
    grep -E '^  (sum_)?dtb ' ~/prep.txt > ~/dtb.cfg &&
    su -c "sh $HOME/dtb.sh put"

(The first prepare command says STOP on trimmed images; the second then takes their only pair.)

Boot rom. The screen should show OWN DTB, ABL VALUES ADDED IN n MS and BOOTING WITH THE ENTRY'S OWN
DEVICE TREE. Note n. In Android, `su -c "ls /proc/device-tree/sky,prepared"` finds the file only if the
own tree is in use. A hang: force off, tap Volume Up at boot. Back to ABL's tree: `su -c "sh $HOME/dtb.sh undo"`.

### A 6.6 ROM
**Do not boot one yet.** The patched first-stage init (T7) is not written. A test ramdisk as built would
mount the real super and the real /data.

When it is: put the ROM's boot, vendor_boot and dtbo in cust, pick the pair with
`python tools/prepare_dtb.py vendor_boot.img dtbo.img --list` (indexes differ from your phone's; take the
entry for your board and RAM size), prepare, and add `kernel other` to the entry.

## Own device tree, short way
In the unzipped repo (`pkg install python clang`), while the main ROM or rom is running:

    bash tools/own_dtb.sh

Boot rom, then `getprop ro.boot.sky_tree` should show own. Back to ABL's tree: `bash tools/own_dtb.sh undo`.
If it hangs: force off, tap Volume Up at boot, run the undo. Tested with fake images on a PC only.

## B18: ask Android which tree booted
B18 is built: save release/patch_boot_b18.py to Downloads, then `bash ~/storage/downloads/flash_loader.sh B18`. After booting rom:

    getprop | grep ro.boot.sky_

Expected: sky_loader = rom, sky_build = B18, sky_tree = abl (ABL's device tree) or own (the entry's own).

## Trimmed vendor_boot and dtbo in cust (only after B16 is flashed)
B15 rejects trimmed images. Put trim_dt.py in Downloads. This reads the full copies from cust,
keeps them in ~, trims them, writes the small ones back and compares.

    cd ~ && cat > trim.sh <<'END'
    set -e
    h=/data/data/com.termux/files/home
    mkdir -p /mnt/cust
    mount -t ext4 /dev/block/by-name/cust /mnt/cust
    trap 'cd /; umount /mnt/cust' EXIT
    d=/mnt/cust/roms/test1
    case "$1" in
    get) cp -n $d/vendor_boot.img $h/vendor_boot.full.img; cp -n $d/dtbo.img $h/dtbo.full.img
         chmod 644 $h/vendor_boot.full.img $h/dtbo.full.img ;;
    put) for n in vendor_boot dtbo; do
           cp $h/$2/${n}$3 $d/$n.img; sync; cmp $h/$2/${n}$3 $d/$n.img; done
         echo "COPY OK" ;;
    esac
    END
    su -c "sh $HOME/trim.sh get" &&
    mkdir -p small &&
    n=$(su -c "cat /proc/bootconfig" | grep -a 'androidboot.dtb_idx' | tr -cd 0-9) &&
    m=$(su -c "cat /proc/bootconfig" | grep -a 'androidboot.dtbo_idx' | tr -cd 0-9) &&
    python ~/storage/downloads/trim_dt.py vendor_boot.full.img dtbo.full.img --dtb $n --dtbo $m -o small &&
    su -c "sh $HOME/trim.sh put small _trim.img"

To go back to the full copies: `su -c "sh $HOME/trim.sh put . .full.img"`.
The boot.cfg sums stay valid: kernel and ramdisks are unchanged.

The two full copies here must be your main ROM's. For another ROM's images add
`--ref vendor_boot.full.img dtbo.full.img` and give that ROM's files first.

## Rename the old entry (run once)
The entry is now `rom`. The patched init takes its image folder from this name (/data/gsi/test/rom).
From the unzipped repo: `bash tools/own_dtb.sh rename`, then check with `getprop ro.boot.sky_loader` after booting it.
The old file is kept as boot.cfg.before_rename. The folder /roms/test1 on cust does not change.

