//! Unit tests for fit-boot: what can stand between the boot contents and the end of the slot. Run with: cargo test
use super::*;

const N: usize = 8 << 20;

/// A v4 boot of `len` bytes: contents, `tail` (the boot signature), vbmeta, footer.
fn boot(len: usize, tail: usize) -> (Vec<u8>, usize) {
    let mut d = vec![0u8; len];
    d[..8].copy_from_slice(b"ANDROID!");
    for (at, v) in [(8, 5000u32), (12, 3000), (20, 1584), (40, 4)] {
        d[at..at + 4].copy_from_slice(&v.to_le_bytes());
    }
    d[P..P + 5000].fill(1);
    d[3 * P..3 * P + 3000].fill(2);
    let end = boot_end(&d).unwrap();
    d[end..end + tail].fill(3);
    let off = end + tail;
    d[off..off + 1000].fill(4);
    d[off..off + 4].copy_from_slice(b"AVB0");
    let f = len - FOOT;
    d[f..f + 4].copy_from_slice(b"AVBf");
    for (at, v) in [(12, off), (20, off), (28, 1000)] {
        d[f + at..f + at + 8].copy_from_slice(&(v as u64).to_be_bytes());
    }
    (d, end)
}

/// Contents the same, GAP bytes free, then the same tail and vbmeta, and a footer that names them.
fn check(img: &[u8], end: usize, tail: usize) {
    let out = fit_boot(img, N).unwrap();
    assert_eq!(out.len(), N);
    assert!(out[..end] == img[..end] && out[end..end + GAP].iter().all(|&b| b == 0));
    assert!(out[end + GAP..end + GAP + tail + 1000] == img[end..end + tail + 1000]);
    let off = end + GAP + tail;
    assert_eq!(footer(&out, N - FOOT, end), Some((off, off, 1000)));
    assert!(out[off + 1000..N - FOOT].iter().all(|&b| b == 0));
    assert!(fit_boot(&out, N).unwrap() == out, "a second run changed it");
}

#[test]
fn moves_signature_and_vbmeta() {
    for tail in [0, 16384] {
        let (d, end) = boot(N, tail);
        check(&d, end, tail);
        let (d, end) = boot(N / 2, tail); // a file shorter than the slot
        check(&d, end, tail);
    }
}

#[test]
fn footer_in_the_middle() {
    for tail in [0, 16384] {
        let (mut d, end) = boot(N / 2, tail);
        d.resize(N, 0);
        check(&d, end, tail);
        d[N - FOOT..N - FOOT + 4].copy_from_slice(b"AVBf"); // left from the larger image before it
        check(&d, end, tail);
        d[N - FOOT] = b'x';
        assert!(fit_boot(&d, N).is_err());
    }
}

#[test]
fn refuses_what_it_does_not_know() {
    let (d, end) = boot(N, 16384);
    let mut e = d.clone();
    e[end + 16384 + 2000] = 9; // behind the vbmeta
    assert!(fit_boot(&e, N).is_err());
    let mut e = d.clone();
    e[end + 16384] = 0; // the footer names no vbmeta
    assert!(fit_boot(&e, N).is_err());
    let (small, _) = boot(GAP, 16384);
    assert!(fit_boot(&small, GAP).is_err()); // no room
    // no footer: nothing is moved, so that patch-boot finds the data and stops
    let mut e = d;
    e[N - FOOT..].fill(0);
    assert!(fit_boot(&e, N).unwrap() == e);
}
