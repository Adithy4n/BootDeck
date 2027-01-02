//! fit-boot, unloader, make-super, prop-guard, pick-init
use crate::images::{PARTITIONS, boot_end, boot_version, cut, has, pad, push_padded, signature_size, u32le, vendor_layout};
use crate::text::{SPARSE, be};
use anyhow::{Context, Result, bail, ensure};
use std::{fs, io::Read, path::Path, process::Command};

const P: usize = 4096;
const GAP: usize = 1 << 20;
const FOOT: usize = 64; // an AVB footer

fn be64(d: &[u8], o: usize) -> Result<usize> {
    let v = ((be(d, o)? as u64) << 32) | be(d, o + 4)? as u64;
    // far above any image, so the sums below cannot overflow
    ensure!(v < 1 << 48, "unexpected AVB layout");
    Ok(v as usize)
}

/// (size of the signed part, place of the vbmeta, its size) from the AVB footer at `at`, if it fits this image.
fn footer(d: &[u8], at: usize, end: usize) -> Option<(usize, usize, usize)> {
    let foot = d.get(at..at + FOOT).filter(|f| f.starts_with(b"AVBf"))?;
    let (orig, off, size) = (be64(foot, 12).ok()?, be64(foot, 20).ok()?, be64(foot, 28).ok()?);
    (end <= off && orig <= off && size >= 4 && off + size <= at && d[off..].starts_with(b"AVB0")).then_some((orig, off, size))
}

/// The image as long as the partition, with GAP free bytes after the boot contents for the loader.
/// What stands there (a 16 KiB boot signature, then the vbmeta) moves as one block, and the footer follows.
pub fn fit_boot(img: &[u8], n: usize) -> Result<Vec<u8>> {
    let end = boot_end(img)?;
    ensure!(img.len() <= n, "image is larger than the partition");
    let last = img.len() - FOOT;
    let mut at = last;
    if footer(img, at, end).is_none() {
        // a smaller image flashed to a larger partition has its footer at its own end
        let found: Vec<usize> = (end + P..img.len()).step_by(P).map(|e| e - FOOT)
            .filter(|&a| footer(img, a, end).is_some()).collect();
        ensure!(found.len() < 2, "more than one AVB footer");
        let stale = img[last..].starts_with(b"AVBf");
        let Some(&a) = found.first() else {
            ensure!(!stale, "unexpected AVB layout");
            let mut d = img.to_vec();
            d.resize(n, 0);
            return Ok(d);
        };
        ensure!(stale || img[last..].iter().all(|&b| b == 0), "unknown data where the AVB footer belongs");
        at = a;
    }
    let (mut orig, mut off, size) = footer(img, at, end).context("unexpected AVB layout")?;
    let mut d = img.to_vec();
    let mut foot = d[at..at + FOOT].to_vec();
    d[at..at + FOOT].fill(0);
    d[last..].fill(0);
    d.resize(n, 0);
    if off < end + GAP || d[end..end + GAP].iter().any(|&b| b != 0) {
        let stop = off + size;
        ensure!(stop + GAP <= n - FOOT, "no room to move vbmeta");
        ensure!(d[stop..stop + GAP].iter().all(|&b| b == 0), "unknown data after vbmeta");
        d.copy_within(end..stop, end + GAP);
        d[end..end + GAP].fill(0);
        orig += GAP;
        off += GAP;
    }
    // KernelSU refuses a boot whose contents, with the loader, are longer than this
    orig = orig.max(end + GAP);
    foot[12..20].copy_from_slice(&(orig as u64).to_be_bytes());
    foot[20..28].copy_from_slice(&(off as u64).to_be_bytes());
    d[n - FOOT..].copy_from_slice(&foot);
    Ok(d)
}

pub fn unload_with(slot: &[u8], stock: &[u8]) -> Result<Vec<u8>> {
    let version = boot_version(slot).context("the slot")?;
    ensure!(version == boot_version(stock).context("the stock image")?, "the slot and the stock image have different headers");
    ensure!(has(slot, b"SKY LOADER"), "the slot has no loader");
    ensure!(!has(stock, b"SKY LOADER"), "the stock image has the loader too");
    let (k, sk) = (u32le(stock, 8)?, u32le(slot, 8)?);
    // the loader changes only the first 64 kernel bytes and appends
    ensure!(64 < k && k <= sk && stock.len() >= P + k && slot.len() >= P + k && slot[4160..P + k] == stock[4160..P + k],
        "kernels differ");
    unload(slot, &stock[P..P + k])
}

/// The slot with `kernel` in place of the kernel and loader in it. The ramdisk (root) stays.
pub fn unload(slot: &[u8], kernel: &[u8]) -> Result<Vec<u8>> {
    let (sk, r, sig) = (u32le(slot, 8)?, u32le(slot, 12)?, signature_size(slot)?);
    let a = P + pad(sk, P);
    let b = a + pad(r, P);
    let end = b + pad(sig, P);
    ensure!(end <= slot.len(), "the slot dump is cut short");
    let mut new = slot[..P].to_vec();
    new[8..12].copy_from_slice(&(kernel.len() as u32).to_le_bytes());
    for part in [kernel, cut(slot, a, r), cut(slot, b, sig)] {
        push_padded(&mut new, part);
    }
    new.resize(new.len().max(end), 0);
    if new.len() < slot.len() {
        new.extend_from_slice(&slot[new.len()..]);
    }
    ensure!(new.len() == slot.len() && !has(&new, b"SKY LOADER"), "the loader is still there");
    Ok(new)
}

/// shlex.quote
fn quote(s: &str) -> String {
    if !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || "@%+=:,./-_".contains(c)) {
        s.into()
    } else {
        format!("'{}'", s.replace('\'', "'\"'\"'"))
    }
}

pub(crate) fn super_command(folder: &str, output: &str) -> Result<Vec<String>> {
    const MIB: u64 = 1 << 20;
    let mut parts = Vec::new();
    for name in PARTITIONS {
        let path = Path::new(folder).join(format!("{name}.img"));
        if !path.is_file() {
            continue;
        }
        let mut head = Vec::new();
        fs::File::open(&path)?.take(4).read_to_end(&mut head)?;
        let shown = path.to_str().context("path is not UTF-8")?.to_owned();
        ensure!(head != SPARSE, "{shown} is sparse; run simg2img first");
        let size = fs::metadata(&path)?.len().div_ceil(4096) * 4096;
        parts.push((format!("{name}_a"), shown, size));
    }
    ensure!(["system_a", "vendor_a"].iter().all(|n| parts.iter().any(|p| p.0 == *n)),
        "system.img and vendor.img are required");
    let group: u64 = parts.iter().map(|p| p.2.div_ceil(MIB) * MIB).sum();
    let mut cmd: Vec<String> = ["lpmake", "--metadata-size", "65536", "--metadata-slots", "2", "--device"]
        .map(String::from).to_vec();
    cmd.extend([format!("super:{}", group + 8 * MIB), "--group".into(), format!("test_a:{group}")]);
    for (name, path, size) in &parts {
        cmd.extend(["--partition".into(), format!("{name}:readonly:{size}:test_a"),
            "--image".into(), format!("{name}={path}")]);
    }
    cmd.extend(["--output".into(), output.into()]);
    Ok(cmd)
}

pub fn make_super(folder: &str, output: &str, run: bool) -> Result<()> {
    let cmd = super_command(folder, output)?;
    println!("{}", cmd.iter().map(|s| quote(s)).collect::<Vec<_>>().join(" "));
    if run {
        ensure!(!Path::new(output).exists(), "{output} exists; not overwriting");
        ensure!(Command::new(&cmd[0]).args(&cmd[1..]).status()?.success(), "lpmake failed");
    }
    Ok(())
}

const PROP: &[u8] = b"ro.crypto.metadata_init_delete_all_keys.enabled";

/// For a `PROP ?= value` line: (length of the part kept, length of the whole match, value is false).
fn prop_line(line: &[u8]) -> Option<(usize, usize, bool)> {
    let blank = |mut i: usize| {
        while matches!(line.get(i), Some(b' ' | b'\t')) {
            i += 1;
        }
        i
    };
    let mut i = blank(0);
    if !line[i..].starts_with(PROP) {
        return None;
    }
    i = blank(i + PROP.len());
    if line.get(i) == Some(&b'?') {
        i += 1;
    }
    if line.get(i) != Some(&b'=') {
        return None;
    }
    let keep = i + 1;
    let v = blank(keep);
    let end = line[v..].iter().position(|&b| b == b'\r' || b == b'\n').map_or(line.len(), |p| v + p);
    let value = line[v..end].trim_ascii();
    Some((keep, end, [&b"false"[..], b"0", b"n", b"no", b"off"].contains(&value)))
}

pub fn prop_guard(top: &Path, fix: bool) -> Result<()> {
    for entry in fs::read_dir(top).with_context(|| top.display().to_string())? {
        let entry = entry?;
        let (path, kind) = (entry.path(), entry.file_type()?);
        if kind.is_dir() {
            prop_guard(&path, fix)?;
            continue;
        }
        let name = entry.file_name();
        let name = name.as_encoded_bytes();
        // symlinks could point outside the image, at the running main ROM
        if kind.is_symlink() || ![&b".prop"[..], b".rc", b"prop.default"].iter().any(|s| name.ends_with(s)) {
            continue;
        }
        let data = fs::read(&path)?;
        if !has(&data, PROP) {
            continue;
        }
        let shown = path.display();
        let prop = String::from_utf8_lossy(PROP);
        ensure!(!name.ends_with(b".rc"), "an init script names {prop}: {shown}");
        let lines: Vec<&[u8]> = data.split_inclusive(|&b| b == b'\n').collect();
        if !lines.iter().any(|l| prop_line(l).is_some_and(|m| !m.2)) {
            continue;
        }
        ensure!(fix, "{prop} would delete the main ROM's keys: {shown}");
        let mut out = Vec::new();
        for l in lines {
            match prop_line(l) {
                Some((keep, end, _)) => {
                    out.extend_from_slice(&l[..keep]);
                    out.extend_from_slice(b"false");
                    out.extend_from_slice(&l[end..]);
                }
                None => out.extend_from_slice(l),
            }
        }
        fs::write(&path, out)?; // same inode: label and owner stay
    }
    Ok(())
}

fn boot_id(img: &[u8]) -> Result<Option<String>> {
    boot_version(img)?;
    let (ksize, rsize) = (u32le(img, 8)?, u32le(img, 12)?);
    let cpio = crate::ramdisk::unpack(cut(img, P + pad(ksize, P), rsize))?;
    let mut id = None;
    crate::ramdisk::rewrite(&cpio, "system/etc/ramdisk/build.prop", |text| {
        for line in text.split(|&b| b == b'\n') {
            if let Some(rest) = line.strip_prefix(b"ro.bootimage.build.id=") {
                let word: Vec<u8> = rest.iter().copied().take_while(|&b| !matches!(b, 9..=13 | b' ')).collect();
                if !word.is_empty() {
                    id = Some(String::from_utf8_lossy(&word).into_owned());
                }
            }
        }
        text.to_vec()
    })?;
    Ok(id)
}

/// The same from vendor_boot, for a ROM whose boot ramdisk has no build.prop (pipa): the recovery in it names the build.
fn vendor_id(img: &[u8]) -> Result<Option<String>> {
    let l = vendor_layout(img)?;
    if l.version != 3 {
        return Ok(None);
    }
    let cpio = crate::ramdisk::unpack(cut(img, l.ramdisk, l.rsize))?;
    let mut ids = std::collections::BTreeSet::new();
    crate::ramdisk::rewrite(&cpio, "prop.default", |text| {
        let lines = String::from_utf8_lossy(text).into_owned();
        ids.extend(lines.lines().filter_map(|l| l.strip_prefix("ro.build.id=")).map(|v| v.trim().to_string()));
        text.to_vec()
    })?;
    ensure!(ids.len() < 2, "vendor_boot names more than one build ID");
    Ok(ids.pop_first().filter(|v| !v.is_empty()))
}

fn build_code(s: &str) -> Option<&str> {
    let b = s.as_bytes();
    (b.len() > 4 && b[..4].iter().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit()) && b[4] == b'.')
        .then(|| &s[..4])
}

/// The build ID in post-build: what follows `:[^/:]+/`, if it starts like XXXX.NNNNNN.NNN
fn post_build_id(s: &str) -> Option<&str> {
    let digits = |d: &str, n: usize| d.len() >= n && d.as_bytes()[..n].iter().all(u8::is_ascii_digit);
    for (i, _) in s.match_indices(':') {
        let rest = &s[i + 1..];
        let Some(slash) = rest.find(['/', ':']) else { continue };
        if slash == 0 || rest.as_bytes()[slash] != b'/' {
            continue;
        }
        let id = &rest[slash + 1..];
        if build_code(id).is_some()
            && digits(&id[5..], 6)
            && id[11..].starts_with('.')
            && digits(&id[12..], 3)
        {
            return id.split(['/', ':']).next();
        }
    }
    None
}

/// The init for a build code, and the SDK level such a ROM has.
fn init_for(code: &str) -> Option<(&'static str, &'static str)> {
    Some(match code {
        "BP2A" => ("android-16.0.0_r1", "36"),
        "BP4A" => ("android-16.0.0_r4", "36"),
        "CP2A" => ("android-17.0.0_r1", "37"),
        "CP4A" => ("android-17.0.0_r2", "37"),
        _ => return None,
    })
}

/// The init for a whole build ID. Qualcomm's source tree puts its own ID before the Android one it is based on
/// (AOSPA: CQ2A.260820.002-CP2A.260605.016): the first part we have an init for counts.
fn init_for_id(id: &str) -> Option<(&'static str, &'static str)> {
    id.split('-').filter_map(build_code).find_map(init_for)
}

/// The same for an installed ROM, whose OTA is not at hand.
pub fn init_of(boot: &[u8], vendor_boot: &[u8]) -> Result<&'static str> {
    let id = match boot_id(boot)? {
        Some(i) => Some(i),
        None => vendor_id(vendor_boot)?,
    }.context("the ROM's boot files do not name its build: use Flash ROM")?;
    Ok(init_for_id(&id).with_context(|| format!("no init for build {id}"))?.0)
}

/// The ROM's build ID, where it is from, and its SDK level.
fn build_id(ota: &str, boot: Option<&str>, vendor_boot: Option<&str>) -> Result<(String, &'static str, String)> {
    let mut id = match boot {
        Some(b) => boot_id(&fs::read(b)?)?,
        None => None,
    };
    if let (None, Some(v)) = (&id, vendor_boot) {
        id = vendor_id(&fs::read(v)?)?;
    }
    let mut zip = zip::ZipArchive::new(fs::File::open(ota)?)?;
    let mut text = String::new();
    zip.by_name("META-INF/com/android/metadata")?.read_to_string(&mut text)?;
    let meta = |key: &str| text.lines().rev().find_map(|l| l.split_once('=').filter(|p| p.0 == key)).map_or("", |p| p.1);
    let build = id.as_deref().or_else(|| post_build_id(meta("post-build")));
    let Some(build) = build.filter(|b| build_code(b).is_some()) else { bail!("no build ID in the ROM") };
    let from = if id.is_some() { "boot files" } else { "OTA metadata" };
    Ok((build.to_string(), from, meta("post-sdk-level").trim().to_string()))
}

pub fn pick_init(ota: &str, boot: Option<&str>, vendor_boot: Option<&str>) -> Result<&'static str> {
    let (build, from, level) = build_id(ota, boot, vendor_boot)?;
    let Some((tag, sdk)) = init_for_id(&build) else { bail!("no init for build {build} (from the {from})") };
    ensure!(level == sdk, "build ID ({from}) and SDK level of the ROM do not agree");
    Ok(tag)
}

pub fn print_build_id(ota: &str, boot: &str, vendor_boot: &str) -> Result<()> {
    println!("{}", build_id(ota, Some(boot), Some(vendor_boot))?.0);
    Ok(())
}

#[cfg(test)]
#[path = "fit_tests.rs"]
mod tests;

#[cfg(test)]
#[path = "pick_tests.rs"]
mod pick_tests;
