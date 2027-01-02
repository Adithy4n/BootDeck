//! Unit tests for patch-ramdisk. Run with: cargo test
use super::*;

/// Name, mode and data of every entry, in order.
fn list(cpio: &[u8]) -> Vec<(String, u32, Vec<u8>)> {
    let (mut out, mut pos) = (Vec::new(), 0);
    while cpio[pos..].starts_with(b"070701") {
        let f = |i: usize| u32::from_str_radix(std::str::from_utf8(&cpio[pos + 6 + 8 * i..pos + 14 + 8 * i]).unwrap(), 16).unwrap();
        let (mode, size, len) = (f(1), f(6) as usize, f(11) as usize);
        let name = String::from_utf8(cpio[pos + 110..pos + 109 + len].to_vec()).unwrap();
        let data = pos + pad(110 + len, 4);
        out.push((name, mode, cpio[data..data + size].to_vec()));
        pos = data + pad(size, 4);
    }
    out
}

/// A ramdisk without /system (AOSPA): the kernel makes a file only if its folder came before it.
#[test]
fn build_prop_comes_with_its_folders() {
    let mut old = b"070701".to_vec();
    for v in [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 11, 0] {
        old.extend_from_slice(format!("{v:08X}").as_bytes());
    }
    old.extend_from_slice(b"TRAILER!!!\0\0\0\0");
    let new = add_prop_file(&old, Some("CQ2A.260820.002-CP2A.260605.016")).unwrap();
    let all = list(&new);
    let names: Vec<&str> = all.iter().map(|e| e.0.as_str()).collect();
    assert_eq!(names, ["system", "system/etc", "system/etc/ramdisk", PROP_FILE, "TRAILER!!!"]);
    assert!(all[..3].iter().all(|e| e.1 == 0o040755 && e.2.is_empty()));
    assert_eq!(all[3].1, 0o100644);
    assert_eq!(all[3].2, b"ro.bootimage.build.id=CQ2A.260820.002-CP2A.260605.016\nro.gsid.image_running=1\npersist.sys.disable_rescue=true\n");
    assert!(has_prop(&new).unwrap());
    assert_eq!(list(&add_prop_file(&old, None).unwrap())[3].2, b"ro.gsid.image_running=1\npersist.sys.disable_rescue=true\n");
}
