//! The phones this project supports. What is special about one is in devices/NAME/; it is listed here and in the
//! scripts (tests/test_wiring.sh checks that the lists agree).
//! Built with SKY_DEVICE=NAME, skytool holds only that phone's loader and refuses the others.
use crate::images::boot_version;
use anyhow::{Context, Result};

pub(crate) struct Device {
    /// ro.product.device
    pub(crate) name: &'static str,
    /// Boot image header version. It also tells which phone a boot image is for.
    header: usize,
    /// The loader: its addresses are this phone's. Empty: this build is not for that phone.
    pub(crate) loader: &'static [u8],
}

const fn same(a: &str, b: &str) -> bool {
    let (a, b) = (a.as_bytes(), b.as_bytes());
    let mut i = 0;
    while i < a.len() && i < b.len() && a[i] == b[i] {
        i += 1;
    }
    i == a.len() && i == b.len()
}

const fn wanted(name: &str) -> bool {
    match option_env!("SKY_DEVICE") {
        None => true,
        Some(only) => only.is_empty() || same(only, "all") || same(only, name),
    }
}

macro_rules! device {
    ($name:literal, $header:literal) => {
        Device {
            name: $name,
            header: $header,
            loader: if wanted($name) {
                let stub: &[u8] = include_bytes!(concat!("../../devices/", $name, "/stub.bin"));
                stub
            } else {
                &[]
            },
        }
    };
}

const DEVICES: [Device; 2] = [
    device!("sky", 4),
    device!("pipa", 3),
];
const _: () = assert!(!DEVICES[0].loader.is_empty() || !DEVICES[1].loader.is_empty(), "SKY_DEVICE names no known phone");

/// The phones this build is for.
fn built() -> impl Iterator<Item = &'static Device> {
    const ALL: &[Device] = &DEVICES;
    ALL.iter().filter(|d| !d.loader.is_empty())
}

/// The phone with this ro.product.device.
pub(crate) fn named(name: &str) -> Result<&'static Device> {
    built().find(|d| d.name == name.trim()).with_context(|| {
        format!("this phone is not {}", built().map(|d| d.name).collect::<Vec<_>>().join(" or "))
    })
}

/// The phone this runs on.
pub(crate) fn running() -> Result<&'static Device> {
    let out = std::process::Command::new("getprop").arg("ro.product.device").output().context("getprop")?.stdout;
    named(&String::from_utf8_lossy(&out))
}

/// The phone a boot image is for. flash_loader.sh checks the result against the phone itself.
pub(crate) fn of_boot(img: &[u8]) -> Result<&'static Device> {
    let version = boot_version(img)?;
    built().find(|d| d.header == version).context("this skytool has no loader for a phone with this boot header")
}
