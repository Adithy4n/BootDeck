//! What the other modules share: reading images, and the names and marks used across them.
use anyhow::{Context, Result, ensure};

/// Dynamic partitions the test super may hold, in the order they are laid out.
pub(crate) const PARTITIONS: [&str; 8] =
    ["system", "system_ext", "product", "vendor", "vendor_dlkm", "system_dlkm", "odm", "odm_dlkm"];
/// Text that only an init patched by patch-init contains.
pub(crate) const INIT_MARK: &[u8] = b"sky: device setup failed";
/// Start of an lz4 legacy stream.
pub(crate) const LZ4: &[u8] = b"\x02\x21\x4c\x18";
/// Labels the dummy misc; without it the boot HAL cannot open it.
pub(crate) const MISC_LABEL: &[u8] = b"/dev/block/mapper/misc u:object_r:misc_block_device:s0\n";

const KEY: &[u8] = b"androidboot.init_fatal_reboot_target";

pub(crate) fn u32le(d: &[u8], o: usize) -> Result<usize> {
    let b = d.get(o..o + 4).context("image is too short")?;
    Ok(u32::from_le_bytes(b.try_into()?) as usize)
}

/// Append `d`, then zeros up to a whole number of 4096 byte pages.
pub(crate) fn push_padded(out: &mut Vec<u8>, d: &[u8]) {
    out.extend_from_slice(d);
    out.resize(out.len() + pad(d.len(), 4096) - d.len(), 0);
}

/// Does `d` contain `mark`?
pub(crate) fn has(d: &[u8], mark: &[u8]) -> bool {
    d.windows(mark.len()).any(|w| w == mark)
}

pub(crate) fn pad(n: usize, page: usize) -> usize {
    n.div_ceil(page) * page
}

/// A slice that is cut off at the end instead of failing.
pub(crate) fn cut(d: &[u8], from: usize, len: usize) -> &[u8] {
    let a = from.min(d.len());
    &d[a..from.saturating_add(len).min(d.len())]
}

/// Header version of a boot image: 4 (sky) or 3 (pipa). The fields these tools use sit at the same place in both.
pub(crate) fn boot_version(img: &[u8]) -> Result<usize> {
    let known = img.len() >= 4096 && img.starts_with(b"ANDROID!") && matches!(u32le(img, 40)?, 3 | 4);
    ensure!(known, "not a v3 or v4 boot image");
    u32le(img, 40)
}

/// Size of the signature after the ramdisk; v3 has none.
pub(crate) fn signature_size(img: &[u8]) -> Result<usize> {
    if boot_version(img)? == 4 { u32le(img, 1580) } else { Ok(0) }
}

/// Sizes and places in a vendor_boot. v3 has one ramdisk, and no table and no bootconfig.
pub(crate) struct VendorLayout {
    pub(crate) version: usize,
    pub(crate) hsize: usize,
    pub(crate) ramdisk: usize,
    pub(crate) rsize: usize,
    pub(crate) dtb: usize,
    pub(crate) dsize: usize,
    pub(crate) table: usize,
    pub(crate) tsize: usize,
    pub(crate) bootconfig: usize,
    pub(crate) bsize: usize,
}

pub(crate) fn vendor_layout(img: &[u8]) -> Result<VendorLayout> {
    const PAGE: usize = 4096;
    ensure!(img.len() >= PAGE && img.starts_with(b"VNDRBOOT") && matches!(u32le(img, 8)?, 3 | 4) && u32le(img, 12)? == PAGE,
        "not a v3 or v4 vendor_boot with 4096 pages");
    let (version, rsize, hsize, dsize) = (u32le(img, 8)?, u32le(img, 24)?, u32le(img, 2096)?, u32le(img, 2100)?);
    ensure!(hsize >= if version == 4 { 2128 } else { 2112 }, "vendor_boot header is too short");
    let (tsize, bsize) = if version == 4 { (u32le(img, 2112)?, u32le(img, 2124)?) } else { (0, 0) };
    let ramdisk = pad(hsize, PAGE);
    let dtb = ramdisk + pad(rsize, PAGE);
    let table = dtb + pad(dsize, PAGE);
    let bootconfig = table + pad(tsize, PAGE);
    let end = if tsize != 0 || bsize != 0 { bootconfig + bsize } else { dtb + dsize };
    ensure!(end <= img.len(), "vendor_boot is truncated");
    Ok(VendorLayout { version, hsize, ramdisk, rsize, dtb, dsize, table, tsize, bootconfig, bsize })
}

/// Put `words` in the kernel command line of a vendor_boot, without the ones `gone` picks.
pub(crate) fn edit_cmdline(img: &mut [u8], gone: impl Fn(&[u8]) -> bool, add: &[u8]) -> Result<()> {
    let field = img.get_mut(28..28 + 2048).context("image is too short")?;
    let text = field.split(|&b| b == 0).next().unwrap_or_default();
    let mut words: Vec<&[u8]> = text.split(|&b| b == b' ').filter(|w| !w.is_empty() && !gone(w)).collect();
    if !add.is_empty() {
        words.push(add);
    }
    let line = words.join(&b' ');
    ensure!(line.len() < field.len(), "the kernel command line is full");
    field.fill(0);
    field[..line.len()].copy_from_slice(&line);
    Ok(())
}

/// Where the contents of a boot image end. Fails if the file is cut short: padding
/// it to the partition size would hide a kernel that is not whole.
pub(crate) fn boot_end(img: &[u8]) -> Result<usize> {
    const PAGE: usize = 4096;
    boot_version(img)?;
    let mut at = PAGE;
    for size in [u32le(img, 8)?, u32le(img, 12)?, signature_size(img)?] {
        ensure!(size == 0 || at + size <= img.len(), "boot image is truncated");
        at += pad(size, PAGE);
    }
    Ok(at)
}

/// Space, tab, line ends, vertical tab and form feed.
pub(crate) fn is_space(b: &u8) -> bool {
    matches!(*b, b' ' | 9..=13)
}

/// `s` without white space at either end.
pub(crate) fn strip(mut s: &[u8]) -> &[u8] {
    while s.first().is_some_and(is_space) {
        s = &s[1..];
    }
    while s.last().is_some_and(is_space) {
        s = &s[..s.len() - 1];
    }
    s
}

/// The key of a `key = value` line.
pub(crate) fn key_of(line: &[u8]) -> &[u8] {
    strip(line.split(|&b| b == b'=').next().unwrap_or(line))
}

/// Copy of a vendor_boot without the panic target key in its bootconfig (v4) or command line (v3).
pub fn strip_bootconfig(mut img: Vec<u8>) -> Result<Vec<u8>> {
    let l = vendor_layout(&img)?;
    if l.version == 3 {
        edit_cmdline(&mut img, |w| key_of(w) == KEY, b"")?;
        return Ok(img);
    }
    let (start, size) = (l.bootconfig, l.bsize);
    let old = img.get(start..start + size).context("bootconfig is outside the image")?;

    let mut new = Vec::with_capacity(size);
    let mut rest = old;
    while !rest.is_empty() {
        // a line ends at \n, \r\n or a lone \r
        let end = match rest.iter().position(|&b| b == b'\n' || b == b'\r') {
            Some(i) if rest[i] == b'\r' && rest.get(i + 1) == Some(&b'\n') => i + 2,
            Some(i) => i + 1,
            None => rest.len(),
        };
        let (line, tail) = rest.split_at(end);
        if key_of(line) != KEY {
            new.extend_from_slice(line);
        }
        rest = tail;
    }
    let len = new.len();
    new.resize(size, 0);
    img[start..start + size].copy_from_slice(&new);
    img[2124..2128].copy_from_slice(&(len as u32).to_le_bytes());
    Ok(img)
}

/// The loader's sum: 32 bit words, order sensitive, the last one padded with zeros.
pub(crate) fn sum32(data: &[u8]) -> u32 {
    data.chunks(4).fold(0u32, |h, c| {
        let mut w = [0; 4];
        w[..c.len()].copy_from_slice(c);
        h.wrapping_mul(31).wrapping_add(u32::from_le_bytes(w))
    })
}

/// The sum_ lines of a boot.cfg entry.
pub fn sums(boot: &[u8], vendor: &[u8]) -> Result<[(&'static str, u32); 3]> {
    ensure!(
        boot.starts_with(b"ANDROID!") && vendor.starts_with(b"VNDRBOOT") && u32le(vendor, 12)? == 4096,
        "not a boot and vendor_boot pair"
    );
    let (ksize, rsize) = (u32le(boot, 8)?, u32le(boot, 12)?);
    let voff = pad(u32le(vendor, 2096)?, 4096);
    Ok([
        ("sum_kernel", sum32(cut(boot, 4096, ksize))),
        ("sum_vramdisk", sum32(cut(vendor, voff, u32le(vendor, 24)?))),
        ("sum_ramdisk", sum32(cut(boot, 4096 + pad(ksize, 4096), rsize))),
    ])
}
