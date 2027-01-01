//! Unit tests for the parts of kernel-flash that change no phone. Run with: cargo test
use super::*;

const PROP_FILE: &str = "system/etc/ramdisk/build.prop";
const FSTAB: &[u8] = b"system /system erofs ro wait\nvendor_dlkm /vendor_dlkm erofs ro wait\n\
system_dlkm /system_dlkm erofs ro wait\n";

fn kernel(tag: u8) -> Vec<u8> {
    let mut h = vec![0; 64];
    h[16..24].copy_from_slice(&0x20000u64.to_le_bytes());
    h[56..60].copy_from_slice(b"ARM\x64");
    h.resize(64 + 3000, tag);
    h
}

fn cpio(files: &[(&str, &[u8])]) -> Vec<u8> {
    let mut out = Vec::new();
    for (name, data) in files.iter().copied().chain([("TRAILER!!!", &b""[..])]) {
        let mut f = [0usize; 13];
        (f[1], f[6], f[11]) = (0o100644, data.len(), name.len() + 1);
        out.extend_from_slice(b"070701");
        for v in f {
            out.extend_from_slice(format!("{v:08X}").as_bytes());
        }
        out.extend_from_slice(name.as_bytes());
        out.push(0);
        out.resize(pad(out.len(), 4), 0);
        out.extend_from_slice(data);
        out.resize(pad(out.len(), 4), 0);
    }
    out
}

fn put(d: &mut [u8], at: usize, v: usize) {
    d[at..at + 4].copy_from_slice(&(v as u32).to_le_bytes());
}

fn boot(kern: &[u8], ramdisk: &[u8]) -> Vec<u8> {
    let mut out = vec![0; PAGE];
    out[..8].copy_from_slice(b"ANDROID!");
    put(&mut out, 8, kern.len());
    put(&mut out, 12, ramdisk.len());
    put(&mut out, 40, 4);
    push_padded(&mut out, kern);
    push_padded(&mut out, ramdisk);
    out
}

fn vendor(frags: &[(usize, Vec<u8>)]) -> Vec<u8> {
    let mut header = vec![0; PAGE];
    header[..8].copy_from_slice(b"VNDRBOOT");
    for (at, v) in [(8, 4), (12, PAGE), (2096, 2128), (2100, 100), (2112, 108 * frags.len()),
        (2116, frags.len()), (2120, 108), (2124, 4)] {
        put(&mut header, at, v);
    }
    let frags = frags.iter().map(|(kind, data)| {
        let mut e = vec![0; 108];
        put(&mut e, 8, *kind);
        (e, data.clone())
    }).collect();
    vendor_write(VendorBoot { header, frags, dtb: vec![b'd'; 100], bootconfig: b"a=b\n".to_vec() }, 0).unwrap()
}

fn test_boot() -> Vec<u8> {
    let files = cpio(&[("init", b"sky: device setup failed"),
        (PROP_FILE, b"ro.gsid.image_running=1\npersist.sys.disable_rescue=true\n")]);
    boot(&kernel(b'o'), &ramdisk::pack(&files))
}

fn test_vendor() -> Vec<u8> {
    vendor(&[(1, ramdisk::pack(&cpio(&[("first_stage_ramdisk/fstab.qcom", FSTAB)]))),
        (3, ramdisk::pack(&cpio(&[("old.ko", b"1")])))])
}

fn tree(n: u8) -> Vec<u8> {
    let mut d = vec![0xd0, 0x0d, 0xfe, 0xed, 0, 0, 0, 64];
    d.resize(64, n);
    d
}

fn has(data: &[u8], needle: &[u8]) -> bool {
    data.windows(needle.len()).any(|w| w == needle)
}

fn names() -> HashSet<String> {
    ["Image.gz", "dtbo.img", "dtb", "dlkm.cpio", "vendor_dlkm.img", "my boot.img", "vendor_boot.img"]
        .iter().map(|s| s.to_string()).collect()
}

const AK: &str = r#"### AnyKernel3
properties() { '
kernel.string=Test; kernel
do.devicecheck=1
device.name1=sky
'; } # end properties
attributes() {
set_perm_recursive 0 0 755 644 $ramdisk/*;
}
BLOCK=boot;
IS_SLOT_DEVICE=1;
. tools/ak3-core.sh;
ui_print "a; b";
dump_boot;
write_boot; # all files in the zip
"#;

#[test]
fn anykernel_sh() {
    let names = names();
    let plan = anykernel(AK, &names, "sky").unwrap();
    let mut files = plan.files.clone();
    files.sort();
    let want = [("dlkm", "dlkm.cpio"), ("dtb", "dtb"), ("dtbo", "dtbo.img"), ("kernel", "Image.gz"),
        ("vendor_dlkm", "vendor_dlkm.img")];
    assert_eq!(files, want.map(|(a, b)| (a.to_string(), b.to_string())));
    assert!(plan.removed.is_empty());
    assert_eq!(plan.messages, ["Test; kernel", "a; b"]);
    let plan = anykernel("flash_generic boot \"my boot.img\"; flash_generic vendor_boot\r\n\
        remove_dlkm system_dlkm\r\n", &names, "sky").unwrap();
    assert_eq!(plan.removed, ["system_dlkm"]);
    assert_eq!(plan.files.len(), 2);
    // the names of the blocks in newer zips, one for each partition
    for name in ["boot_attributes", "init_boot_attributes", "vendor_boot_attributes", "vendor_kernel_boot_attributes"] {
        let text = AK.replace("\nattributes()", &format!("\n{name}()"));
        assert_eq!(anykernel(&text, &names, "sky").unwrap().files, anykernel(AK, &names, "sky").unwrap().files, "{name}");
    }
    assert!(anykernel(&AK.replace("\nattributes()", "\nother_attributes()"), &names, "sky").is_err());
    // the official script's layout: a second partition after reset_ak
    let official = "boot_attributes() {\nset_perm_recursive 0 0 755 644 $RAMDISK/*;\nset_perm_recursive 0 0 750 750 $RAMDISK/init* $RAMDISK/sbin;\n} # end attributes\n\
        BLOCK=boot;\nIS_SLOT_DEVICE=auto;\nRAMDISK_COMPRESSION=auto;\nPATCH_VBMETA_FLAG=auto;\n. tools/ak3-core.sh;\nsplit_boot; # skip\nflash_boot;\n\
        ## vendor_boot\nBLOCK=vendor_boot;\nreset_ak;\nsplit_boot;\nflash_dtb;\n";
    let plan = anykernel(official, &names, "sky").unwrap();
    assert_eq!(plan.files, [("kernel", "Image.gz"), ("dtb", "dtb")].map(|(a, b)| (a.to_string(), b.to_string())));
    let pipa = AK.replace("name1=sky", "name1=pipa");
    for text in ["", "dd if=x of=/dev/block/by-name/boot", "flash_generic super", "flash_generic vbmeta",
        "write_boot; rm x", "block=boot rm", "flash_boot && reboot", "if true; then", "ui_print 'x", "abort no",
        "flash_dtb missing", "flash_dtbo\nflash_dtbo dtb", "flash_generic vendor_dlkm\nremove_dlkm vendor_dlkm",
        pipa.as_str()] {
        assert!(anykernel(text, &names, "sky").is_err(), "accepted {text:?}");
    }
    assert!(anykernel(&pipa, &names, "pipa").is_ok());
    assert!(anykernel("write_boot", &HashSet::new(), "sky").is_err());
    let two = ["Image", "Image.gz"].iter().map(|s| s.to_string()).collect();
    assert!(anykernel("flash_boot", &two, "sky").is_err());
}

#[test]
fn kernels() {
    let new = kernel(b'n');
    assert_eq!(raw_kernel(&new).unwrap(), new);
    assert_eq!(raw_kernel(&ramdisk::pack(&new)).unwrap(), new);
    assert!(raw_kernel(&[b'x'; 100]).is_err());
    assert!(raw_kernel(&ramdisk::pack(&new)[..20]).is_err());
}

#[test]
fn gzip_kernels() {
    let new = kernel(b'n');
    let mut z = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
    z.write_all(&new).unwrap();
    let packed = z.finish().unwrap();
    assert_eq!(raw_kernel(&packed).unwrap(), new);
    assert!(raw_kernel(&packed[..packed.len() - 5]).is_err());
    assert!(raw_kernel(&[&packed[..], b"dtb"].concat()).is_err());
}

#[test]
fn boot_images() {
    let old = test_boot();
    let mut new = kernel(b'n');
    new.resize(new.len() + 9000, 0);
    let out = replace_kernel(&old, &new).unwrap();
    assert_eq!(boot_parts(&out).unwrap(), boot_parts(&old).unwrap());
    assert!(has_patched_init(&out).unwrap());
    assert_eq!(out[PAGE..PAGE + new.len()], new[..]);
    assert!(replace_kernel(&old[..5000], &new).is_err());
}

#[test]
fn whole_boot_images() {
    let mut elf = b"\x7fELF".to_vec();
    elf.resize(18, 0);
    elf.extend_from_slice(b"\xb7\x00sky: device setup failed");
    let old = boot(&kernel(b'o'), &ramdisk::pack(&cpio(&[("init", &elf), (PROP_FILE, b"a=1\n")])));
    let stock = boot(&kernel(b's'), &ramdisk::pack(&cpio(&[("init", b"stock"), ("keep", b"k"),
        (PROP_FILE, b"a=1\n")])));
    let out = new_boot(&stock, &old).unwrap();
    assert!(has_patched_init(&out).unwrap());
    let kern = kernel(b's');
    assert_eq!(out[PAGE..PAGE + kern.len()], kern[..]);
    let files = ramdisk::unpack(boot_parts(&out).unwrap()).unwrap();
    assert!(ramdisk::has_prop(&files).unwrap());
    assert!(has(&files, b"keep"));
    assert_eq!(cpio_init(&files).unwrap(), &elf[..]);
    // a new boot.img that already has the init still gets the property
    let again = new_boot(&old, &old).unwrap();
    assert!(ramdisk::has_prop(&ramdisk::unpack(boot_parts(&again).unwrap()).unwrap()).unwrap());
    assert!(new_boot(&stock, &stock).is_err());
    assert!(new_boot(&stock[..5000], &old).is_err());
}

#[test]
fn vendor_boot_images() {
    let vb = test_vendor();
    let removed = ["vendor_dlkm".to_string()];
    let v = new_vendor_boot(&vb, Some(&cpio(&[("new.ko", &[b'2'; 500])])), &removed, None).unwrap();
    let v = vendor_read(&v).unwrap();
    let platform = ramdisk::unpack(&v.frags[0].1).unwrap();
    assert!(!has(&platform, b"/vendor_dlkm") && has(&platform, b"/system_dlkm"));
    assert!(has(&ramdisk::unpack(&v.frags[1].1).unwrap(), b"new.ko"));
    assert_eq!(v.dtb, vec![b'd'; 100]);
    assert_eq!(v.bootconfig, b"a=b\n");
    let one = vendor(&[(1, ramdisk::pack(&cpio(&[])))]);
    assert!(new_vendor_boot(&one, Some(&cpio(&[])), &[], None).is_err());
    assert!(new_vendor_boot(&vb, Some(&b"junk".repeat(10)), &[], None).is_err());
    assert!(vendor_read(&vb[..6000]).is_err());
}

#[test]
fn device_trees() {
    assert_eq!(trees(&[tree(1), tree(2)].concat()).unwrap(), 2);
    let one = tree(1);
    for wrong in [Vec::new(), vec![b'x'; 64], one[..63].to_vec(), [&one[..], b"junk"].concat()] {
        assert!(trees(&wrong).is_err());
    }
    let vb = test_vendor();
    let good = new_vendor_boot(&vb, None, &[], Some(&one)).unwrap();
    assert_eq!(vendor_read(&whole_vendor_boot(&good).unwrap()).unwrap().dtb, one);
    let mut keyed = vendor_read(&good).unwrap();
    keyed.bootconfig = b"a=b\nandroidboot.init_fatal_reboot_target=recovery\n".to_vec();
    let keyed = vendor_write(keyed, 0).unwrap();
    assert_eq!(vendor_read(&whole_vendor_boot(&keyed).unwrap()).unwrap().bootconfig, b"a=b\n");
    assert!(whole_vendor_boot(&vb).is_err()); // dtb is not a tree
    let mut no_dlkm = vendor_read(&good).unwrap();
    no_dlkm.frags.truncate(1);
    assert!(whole_vendor_boot(&vendor_write(no_dlkm, 0).unwrap()).is_err());
}

#[test]
fn boot_cfg_sums() {
    let cfg = "entry main\n  type slot\nentry rom\n  sum_kernel 1\n  sum_dtb 2\n";
    assert_eq!(new_cfg(cfg, &[("sum_kernel", 255)]), cfg.replace("sum_kernel 1", "sum_kernel   000000FF"));
}

#[test]
fn work_folder() {
    let top = std::env::temp_dir().join(format!("sky-work-{}", std::process::id()));
    let at = |name: &str| top.join(name).to_str().unwrap().to_string();
    for name in ["sky_kernel", "photos"] {
        fs::create_dir_all(at(name)).unwrap();
        fs::write(format!("{}/file", at(name)), b"x").unwrap();
    }
    clear_work(&at("sky_kernel")).unwrap(); // ours: what a stopped run left is removed
    assert_eq!(fs::read_dir(at("sky_kernel")).unwrap().count(), 0);
    assert!(clear_work(&at("photos")).is_err()); // never delete a folder of the user's
    assert!(Path::new(&format!("{}/file", at("photos"))).exists());
    clear_work(&at("new")).unwrap();
    fs::remove_dir_all(top).unwrap();
}

/// pipa: one gzip ramdisk, no table and no bootconfig. A kernel zip may change its dtb and fstab, nothing else.
#[test]
fn vendor_boot_v3() {
    let mut header = vec![0; PAGE];
    header[..8].copy_from_slice(b"VNDRBOOT");
    for (at, v) in [(8, 3), (12, PAGE), (2096, 2112), (2100, 100)] {
        put(&mut header, at, v);
    }
    let line = b"a=1 androidboot.init_fatal_reboot_target=recovery b=2";
    header[28..28 + line.len()].copy_from_slice(line);
    let files = cpio(&[("first_stage_ramdisk/fstab.qcom", FSTAB)]);
    let gz = ramdisk::pack_like(b"\x1f\x8b", &files).unwrap();
    let old = VendorBoot { header, frags: vec![(Vec::new(), gz)], dtb: tree(1), bootconfig: Vec::new() };
    let mut img = vendor_write(old, 0).unwrap();
    put(&mut img, 2100, tree(1).len());

    let new = new_vendor_boot(&img, None, &["system_dlkm".into()], Some(&tree(2))).unwrap();
    let v = vendor_read(&new).unwrap();
    assert_eq!((v.frags.len(), v.dtb), (1, tree(2)));
    assert!(v.frags[0].1.starts_with(b"\x1f\x8b"), "no longer gzip");
    let text = ramdisk::unpack(&v.frags[0].1).unwrap();
    assert!(!has(&text, b"/system_dlkm") && has(&text, b"/vendor_dlkm"));
    assert!(new_vendor_boot(&img, Some(&files), &[], None).is_err()); // it would replace all of the ramdisk
    let whole = whole_vendor_boot(&img).unwrap();
    assert!(whole[28..].starts_with(b"a=1 b=2\0"));
    assert_eq!(whole[2112..], img[2112..]);
    assert!(vendor_read(&img[..img.len() - PAGE]).is_err());
}
