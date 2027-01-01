//! Unit tests for the sky-rip manifest reading and sizing. Run with: cargo test
use super::*;

fn vint(mut v: u64) -> Vec<u8> {
    let mut out = Vec::new();
    while v > 127 {
        out.push((v & 127) as u8 | 128);
        v >>= 7;
    }
    out.push(v as u8);
    out
}

fn blob(n: u64, b: &[u8]) -> Vec<u8> {
    [vint(n << 3 | 2), vint(b.len() as u64), b.to_vec()].concat()
}

fn part(name: &str, size: u64) -> Vec<u8> {
    let info = [vint(1 << 3), vint(size)].concat();
    blob(13, &[blob(1, name.as_bytes()), blob(7, &info)].concat())
}

fn meta(names: &[&str]) -> Vec<u8> {
    let mut group = blob(1, b"g");
    for n in names {
        group.extend(blob(3, n.as_bytes()));
    }
    blob(15, &blob(1, &group))
}

#[test]
fn partition_sizes() {
    let m = [vint(3 << 3), vint(4096), part("system", 3 << 20), part("vendor", 100), part("boot", 5)].concat();
    let got: Vec<(String, u64)> = sizes(&m).unwrap().into_iter().collect();
    let want = [("boot", 5), ("system", 3 << 20), ("vendor", 100)];
    assert_eq!(got, want.map(|(n, s)| (n.to_string(), s)));
    assert!(sizes(&m[..m.len() - 1]).is_err());
}

#[test]
fn unknown_partitions() {
    assert!(unknown(&meta(&["system", "vendor"])).unwrap().is_empty());
    assert_eq!(unknown(&meta(&["system", "mi_ext"])).unwrap(), ["mi_ext"]);
}

#[test]
fn ext4_sizes() {
    let dir = std::env::temp_dir().join(format!("skytool-ext4-{}", std::process::id()));
    fs::create_dir_all(dir.join("lib")).unwrap();
    // sparse: takes no blocks, as du sees compressed files
    fs::File::create(dir.join("lib/a")).unwrap().set_len(300 << 20).unwrap();
    fs::hard_link(dir.join("lib/a"), dir.join("b")).unwrap();
    let n = ext4_size(&dir).unwrap();
    fs::remove_dir_all(&dir).unwrap();
    assert!((300u64 << 20) * 11 / 10 + (128 << 20) <= n && n < 470 << 20, "{n}");
}
