//! Unit tests for the device-mapper messages (no kernel is touched). Run with: cargo test
use super::*;

fn word(m: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(m[at..at + 4].try_into().unwrap())
}

#[test]
fn ioctl_header() {
    let m = message("sky_vlog_vendor_a", 1, b"abc", 1).unwrap();
    assert_eq!(m.len(), HEAD + 3);
    assert_eq!(HEAD, 312);
    assert_eq!([word(&m, 0), word(&m, 4), word(&m, 8)], [4, 0, 0]); // version
    assert_eq!(word(&m, 12), 315); // data_size
    assert_eq!(word(&m, 16), 312); // data_start
    assert_eq!(word(&m, 20), 1); // target_count
    assert_eq!(word(&m, 28), 1); // flags: read only
    assert_eq!(&m[48..66], b"sky_vlog_vendor_a\0");
    assert_eq!(&m[HEAD..], b"abc");
    assert!(message(&"x".repeat(128), 0, b"", 0).is_err());
}

#[test]
fn linear_table() {
    let t = table(libc::makedev(252, 3), 2048 * 512, 8 * 512).unwrap();
    assert_eq!(t[..8], [0; 8]); // first sector
    assert_eq!(t[8..16], 8u64.to_le_bytes()); // length in sectors
    assert_eq!(word(&t, 20) as usize, t.len()); // next
    assert_eq!(&t[24..31], b"linear\0");
    assert_eq!(&t[40..], b"252:3 2048\0\0\0\0\0\0"); // padded to 8
    for (offset, size) in [(1, 512), (0, 100), (0, 0)] {
        assert!(table(0, offset, size).is_err());
    }
}
