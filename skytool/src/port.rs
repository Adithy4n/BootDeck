//! patch-boot, vendor-fix, sky-rip, ramdisk-has and change-init.
use crate::images::{INIT_MARK, MISC_LABEL, PARTITIONS, boot_end, boot_version, cut, has, pad, push_padded, signature_size, sum32, u32le};
use crate::{device, ramdisk, rom, text, tools};
use anyhow::{Context, Result, bail, ensure};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashSet};
use std::ffi::CString;
use std::fs;
use std::io::{Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, PermissionsExt, lchown};
use std::path::{Path, PathBuf};
use std::process::Command;

const PAGE: usize = 4096;
const MIB: u64 = 1 << 20;

// ---- patch-boot ----

const EXIT: usize = 28; // offset of the final branch, see start.S
const STACK: usize = 8192 + 4096 + 0x1c000;

fn branch(src: usize, dst: usize) -> Result<u32> {
    let off = dst as i64 - src as i64;
    ensure!(off % 4 == 0 && (-(1 << 27)..1 << 27).contains(&off), "branch out of range");
    Ok(0x1400_0000 | ((off >> 2) as u32 & 0x3ff_ffff))
}

fn target(word: u32, src: usize) -> Result<usize> {
    ensure!(word >> 26 == 0x05, "kernel header has no branch at offset {src}; unsupported or already changed");
    let mut imm = i64::from(word & 0x3ff_ffff);
    if imm & (1 << 25) != 0 {
        imm -= 1 << 26;
    }
    usize::try_from(src as i64 + 4 * imm).context("branch points outside the kernel")
}

/// What the loader changed in the kernel, kept right after the loader so it can be taken out again.
/// The loader's stack runs over it at boot, in RAM only. All numbers are little endian:
/// magic, kernel size (u32), offset of the branch (u32), the branch (u32), 0 (u32), image_size (u64), SHA-256 of the kernel.
const UNDO: &[u8; 8] = b"SKYUNDO1";
const UNDO_LEN: usize = 64;

fn undo_record(kernel: &[u8], from: usize) -> Vec<u8> {
    let mut r = UNDO.to_vec();
    for n in [kernel.len() as u32, from as u32] {
        r.extend_from_slice(&n.to_le_bytes());
    }
    r.extend_from_slice(&kernel[from..from + 4]);
    r.extend_from_slice(&[0; 4]);
    r.extend_from_slice(&kernel[16..24]);
    r.extend_from_slice(&Sha256::digest(kernel));
    r
}

/// The boot image without its loader, from the record alone. The checksum proves the kernel is the original.
pub fn unload(slot: &[u8]) -> Result<Vec<u8>> {
    let all = cut(slot, PAGE, u32le(slot, 8)?);
    let r = all.len().checked_sub(UNDO_LEN).map(|at| &all[at..]).filter(|r| r.starts_with(UNDO))
        .context("no undo record in this boot: a stock boot.img with the same kernel is needed")?;
    let (size, from) = (u32le(r, 8)?, u32le(r, 12)?);
    ensure!(size >= 64 && size < all.len() && (from == 0 || from == 4), "bad undo record");
    let mut kernel = all[..size].to_vec();
    kernel[from..from + 4].copy_from_slice(&r[16..20]);
    kernel[16..24].copy_from_slice(&r[24..32]);
    ensure!(Sha256::digest(&kernel)[..] == r[32..], "the kernel was changed after the loader was installed");
    tools::unload(slot, &kernel)
}

fn patch_boot(img: &[u8]) -> Result<Vec<u8>> {
    let old_end = boot_end(img)?;
    let (ksize, rsize, sig) = (u32le(img, 8)?, u32le(img, 12)?, signature_size(img)?);
    let mut kernel = cut(img, PAGE, ksize).to_vec();
    ensure!(kernel.get(56..60) == Some(&b"ARMd"[..]), "kernel is compressed or not ARM64");
    // pipa's 4.19 has no EFI header: there the first word is the branch
    let from = if boot_version(img)? == 3 && u32le(&kernel, 0)? >> 26 == 5 { 0 } else { 4 };
    let entry = target(u32le(&kernel, from)? as u32, from)?;
    if entry % PAGE == 0 && entry + 4 <= kernel.len() {
        let w = u32le(&kernel, entry)? as u32;
        ensure!(
            !(w == 0xD53B_E009 || w == 0xD280_0009 || w & 0x9F00_001F == 0x1000_0009),
            "this boot.img is already patched; use the original stock boot.img"
        );
    }
    let undo = undo_record(&kernel, from);
    let at = pad(kernel.len(), PAGE);
    kernel.resize(at, 0);
    let mut stub = device::of_boot(img)?.loader.to_vec();
    stub[EXIT..EXIT + 4].copy_from_slice(&branch(at + EXIT, entry)?.to_le_bytes());
    kernel.extend_from_slice(&stub);
    kernel.extend_from_slice(&undo);
    kernel[from..from + 4].copy_from_slice(&branch(from, at)?.to_le_bytes());
    let old = u64::from_le_bytes(kernel[16..24].try_into()?);
    let need = old.max((kernel.len() + STACK) as u64);
    kernel[16..24].copy_from_slice(&need.to_le_bytes());

    let r = PAGE + pad(ksize, PAGE);
    let s = r + pad(rsize, PAGE);
    let mut out = img.get(..PAGE).context("image is too short")?.to_vec();
    out[8..12].copy_from_slice(&(kernel.len() as u32).to_le_bytes());
    for part in [&kernel[..], cut(img, r, rsize), cut(img, s, sig)] {
        push_padded(&mut out, part);
    }
    // Keep the partition-sized length; leave any AVB data further along where it is.
    // also when the result is longer than the image: what stood behind the boot contents would be lost
    let covered = out.len().min(img.len());
    if let Some(i) = img.get(old_end..covered).and_then(|d| d.iter().position(|&b| b != 0)) {
        let at = old_end + i;
        bail!("patched image would overwrite data after the boot contents: {} at {at:#x}, contents end at {old_end:#x}, \
            the loader needs up to {covered:#x}, {} AVB footer at the end",
            if img[at..].starts_with(b"AVB0") { "AVB data" } else { "unknown data" },
            if img[img.len() - 64..].starts_with(b"AVBf") { "an" } else { "no" });
    }
    if img.len() >= out.len() {
        let n = out.len();
        out.extend_from_slice(&img[n..]);
    }
    Ok(out)
}

pub fn patch_boot_files(input: &str, output: &str) -> Result<()> {
    ensure!(input != output, "input and output must differ");
    let img = fs::read(input)?;
    let (out, stub) = (patch_boot(&img)?, device::of_boot(&img)?.loader);
    fs::File::create_new(output)?.write_all(&out)?;
    println!("written {output} {}", out.len());
    let mark = b"SKY LOADER ";
    if let Some(i) = stub.windows(mark.len()).position(|w| w == mark) {
        let name: String = stub[i + mark.len()..].iter()
            .take_while(|b| b.is_ascii_alphanumeric() || **b == b'.')
            .map(|&b| b as char)
            .collect();
        println!("loader build: {name}");
    }
    Ok(())
}

// ---- vendor-fix ----

const LABEL: &str = "security.selinux";
const CAP: &str = "security.capability";

fn xattr(path: &Path, name: &str) -> Result<Option<Vec<u8>>> {
    let (p, n) = (CString::new(path.as_os_str().as_bytes())?, CString::new(name)?);
    let mut buf = vec![0u8; 4096];
    // SAFETY: both strings are NUL terminated and the length is the buffer's.
    let len = unsafe { libc::lgetxattr(p.as_ptr(), n.as_ptr(), buf.as_mut_ptr().cast(), buf.len()) };
    if len < 0 {
        let e = std::io::Error::last_os_error();
        // anything else must not pass for "it has none"
        ensure!(matches!(e.raw_os_error(), Some(libc::ENODATA | libc::EOPNOTSUPP)),
            "cannot read {name} of {}: {e}", path.display());
        return Ok(None);
    }
    buf.truncate(len as usize);
    Ok(Some(buf))
}

fn set_xattr(path: &Path, name: &str, value: &[u8]) -> Result<()> {
    let (p, n) = (CString::new(path.as_os_str().as_bytes())?, CString::new(name)?);
    // SAFETY: as above.
    let code = unsafe { libc::lsetxattr(p.as_ptr(), n.as_ptr(), value.as_ptr().cast(), value.len(), 0) };
    ensure!(code == 0, "cannot set {name} on {}: {}", path.display(), std::io::Error::last_os_error());
    Ok(())
}

#[derive(PartialEq, Debug)]
struct Meta {
    mode: u32,
    uid: u32,
    gid: u32,
    label: Option<Vec<u8>>,
    cap: Option<Vec<u8>>,
}

fn meta(path: &Path) -> Result<Meta> {
    let st = fs::symlink_metadata(path).with_context(|| path.display().to_string())?;
    // a symlink's permission bits cannot be changed: compare only the type
    let mode = if st.file_type().is_symlink() { 0o120000 } else { st.mode() };
    Ok(Meta { mode, uid: st.uid(), gid: st.gid(), label: xattr(path, LABEL)?, cap: xattr(path, CAP)? })
}

/// Every path under `top`, without following symlinks.
fn walk(top: &Path, out: &mut Vec<PathBuf>) -> Result<()> {
    for e in fs::read_dir(top).with_context(|| top.display().to_string())? {
        let e = e?;
        out.push(e.path());
        if e.file_type()?.is_dir() {
            walk(&e.path(), out)?;
        }
    }
    Ok(())
}

/// Give every copied file the source's owner, mode, label and capability, then check all of them.
fn restore_and_check(src: &Path, dst: &Path) -> Result<()> {
    let mut all = vec![src.to_path_buf()];
    walk(src, &mut all)?;
    let mut pairs = Vec::new();
    for a in all {
        let rel = a.strip_prefix(src)?;
        let b = if rel.as_os_str().is_empty() { dst.to_path_buf() } else { dst.join(rel) };
        pairs.push((a, b));
    }
    for (a, b) in &pairs {
        let want = meta(a)?;
        if want == meta(b)? {
            continue;
        }
        lchown(b, Some(want.uid), Some(want.gid))?; // first: it clears suid and capability
        if want.mode != 0o120000 {
            fs::set_permissions(b, fs::Permissions::from_mode(want.mode & 0o7777))?;
        }
        if let Some(v) = &want.label
            && meta(b)?.label.as_ref() != Some(v)
        {
            set_xattr(b, LABEL, v)?;
        }
        if let Some(v) = &want.cap
            && meta(b)?.cap.as_ref() != Some(v)
        {
            set_xattr(b, CAP, v)?;
        }
    }
    for (a, b) in &pairs {
        let (want, got) = (meta(a)?, meta(b)?);
        ensure!(want == got, "owner, mode, label or capability differs: {} (source {want:?}, copy {got:?})",
            a.display());
    }
    Ok(())
}

/// Label the dummy misc, or the boot HAL cannot open it.
fn label_misc(dst: &Path) -> Result<()> {
    let path = dst.join("etc/selinux/vendor_file_contexts");
    if !path.is_file() {
        println!("WARNING: no vendor_file_contexts, misc is not labelled");
        return Ok(());
    }
    let old = fs::read(&path)?;
    if has(&old, MISC_LABEL) {
        return Ok(());
    }
    let mut f = fs::OpenOptions::new().append(true).open(&path)?; // same inode: label and owner stay
    if !old.is_empty() && !old.ends_with(b"\n") {
        f.write_all(b"\n")?;
    }
    f.write_all(MISC_LABEL)?;
    println!("labelled misc");
    Ok(())
}

fn patch_fstabs(dst: &Path) -> Result<Vec<String>> {
    let mut names = Vec::new();
    for e in fs::read_dir(dst.join("etc"))? {
        let e = e?;
        let name = e.file_name().to_string_lossy().into_owned();
        if name.starts_with("fstab") && !e.file_type()?.is_symlink() {
            names.push(name);
        }
    }
    names.sort();
    let mut done = Vec::new();
    for name in names {
        let path = dst.join("etc").join(&name);
        let old = fs::read_to_string(&path)?;
        if !old.lines().any(|l| !l.starts_with('#') && l.split_whitespace().nth(1) == Some("/data")) {
            continue;
        }
        fs::write(&path, text::sky_fstab(&old)?)?; // same inode: label and owner stay
        done.push(name);
    }
    ensure!(!done.is_empty(), "no vendor fstab with /data found");
    Ok(done)
}

pub fn vendor_fix(src: &str, dst: &str) -> Result<()> {
    let (src, dst) = (Path::new(src), Path::new(dst));
    restore_and_check(src, dst)?;
    println!("patched {}", patch_fstabs(dst)?.join(" "));
    label_misc(dst)?;
    tools::prop_guard(dst, true)
}

// ---- ramdisk-has and change-init ----

fn boot_ramdisk(img: &[u8]) -> Result<&[u8]> {
    let (k, r) = (u32le(img, 8)?, u32le(img, 12)?);
    Ok(cut(img, PAGE + pad(k, PAGE), r))
}

/// Does the ramdisk of boot.img contain this text?
pub fn ramdisk_has(boot: &str, mark: &str) -> Result<bool> {
    let img = fs::read(boot)?;
    Ok(has(&ramdisk::unpack(boot_ramdisk(&img)?)?, mark.as_bytes()))
}

/// Only in the entry of the ROM this runs for.
fn set_sum_ramdisk(cfg: &[u8], sum: u32, rom: &str) -> Result<Vec<u8>> {
    let blank = |b: u8| b == b' ' || b == b'\t';
    let (mut out, mut n, mut mine) = (Vec::new(), 0, false);
    for line in cfg.split_inclusive(|&b| b == b'\n') {
        let words = String::from_utf8_lossy(line);
        let mut words = words.split_whitespace();
        if words.next() == Some("entry") {
            mine = words.next() == Some(rom);
        }
        let start = line.iter().position(|&b| !blank(b)).unwrap_or(line.len());
        if mine && let Some(rest) = line[start..].strip_prefix(b"sum_ramdisk") {
            let gap = rest.iter().position(|&b| !blank(b)).unwrap_or(rest.len());
            let hex = &rest[gap..];
            if gap > 0 && hex.len() >= 8 && hex[..8].iter().all(u8::is_ascii_hexdigit) {
                let at = line.len() - hex.len();
                out.extend_from_slice(&line[..at]);
                out.extend_from_slice(format!("{sum:08X}").as_bytes());
                out.extend_from_slice(&line[at + 8..]);
                n += 1;
                continue;
            }
        }
        out.extend_from_slice(line);
    }
    ensure!(n == 1, "expected one sum_ramdisk line, found {n}");
    Ok(out)
}

/// WORK/boot.img + WORK/boot.cfg + INIT -> WORK/new.img + WORK/new.cfg
pub fn change_init(work: &str, init: &str) -> Result<()> {
    let w = Path::new(work);
    let mut old = fs::read(w.join("boot.img"))?;
    ensure!(
        old.starts_with(b"ANDROID!") && has(&ramdisk::unpack(boot_ramdisk(&old)?)?, INIT_MARK),
        "the boot.img on cust does not have the sky init; use Flash ROM"
    );
    boot_end(&old)?;
    // the cust copy is trimmed: give the new ramdisk room, then trim again
    old.resize(old.len() + (32 << 20), 0);
    let mut new = ramdisk::patch(&old, &fs::read(init)?)?;
    let (k, r) = (u32le(&new, 8)?, u32le(&new, 12)?);
    new.truncate(PAGE + pad(k, PAGE) + pad(r, PAGE));
    let sum = sum32(boot_ramdisk(&new)?);
    let cfg = set_sum_ramdisk(&fs::read(w.join("boot.cfg"))?, sum, &rom::name())?;
    fs::write(w.join("new.img"), new)?;
    fs::write(w.join("new.cfg"), cfg)?;
    Ok(())
}

// ---- sky-rip ----

enum Value<'a> {
    Int(u64),
    Bytes(&'a [u8]),
}

fn varint(d: &[u8], i: &mut usize) -> Result<u64> {
    let (mut v, mut shift) = (0u64, 0);
    loop {
        let b = *d.get(*i).context("bad manifest")?;
        *i += 1;
        ensure!(shift < 64, "bad manifest");
        v |= u64::from(b & 127) << shift;
        shift += 7;
        if b < 128 {
            return Ok(v);
        }
    }
}

fn fields(d: &[u8]) -> Result<Vec<(u64, Value<'_>)>> {
    let (mut out, mut i) = (Vec::new(), 0);
    while i < d.len() {
        let key = varint(d, &mut i)?;
        match key & 7 {
            0 => out.push((key >> 3, Value::Int(varint(d, &mut i)?))),
            2 => {
                let n = usize::try_from(varint(d, &mut i)?)?;
                let end = i.checked_add(n).context("bad manifest")?;
                out.push((key >> 3, Value::Bytes(d.get(i..end).context("bad manifest")?)));
                i = end;
            }
            1 => i += 8,
            5 => i += 4,
            _ => bail!("bad manifest"),
        }
        ensure!(i <= d.len(), "bad manifest");
    }
    Ok(out)
}

/// All length-delimited fields with this number.
fn subs(d: &[u8], number: u64) -> Result<Vec<&[u8]>> {
    Ok(fields(d)?.into_iter()
        .filter_map(|(n, v)| match v {
            Value::Bytes(b) if n == number => Some(b),
            _ => None,
        })
        .collect())
}

fn sizes(manifest: &[u8]) -> Result<BTreeMap<String, u64>> {
    let mut out = BTreeMap::new();
    for part in subs(manifest, 13)? {
        let name = subs(part, 1)?.pop().context("partition has no name")?;
        let info = subs(part, 7)?.pop().context("partition has no new info")?;
        let size = fields(info)?.into_iter().rev().find_map(|(n, v)| match v {
            Value::Int(x) if n == 1 => Some(x),
            _ => None,
        });
        out.insert(String::from_utf8(name.to_vec())?, size.context("partition has no size")?);
    }
    Ok(out)
}

/// Dynamic partitions the OTA lists that this tool would skip.
fn unknown(manifest: &[u8]) -> Result<Vec<String>> {
    let mut names = Vec::new();
    for meta in subs(manifest, 15)? {
        for group in subs(meta, 1)? {
            for name in subs(group, 3)? {
                let name = String::from_utf8(name.to_vec())?;
                if !PARTITIONS.contains(&name.as_str()) {
                    names.push(name);
                }
            }
        }
    }
    names.sort();
    names.dedup();
    Ok(names)
}

fn manifest(ota: &str) -> Result<Vec<u8>> {
    let mut z = zip::ZipArchive::new(fs::File::open(ota)?)?;
    let mut f = z.by_name("payload.bin")?;
    let mut head = [0u8; 24];
    f.read_exact(&mut head)?;
    ensure!(head.starts_with(b"CrAU") && u64::from_be_bytes(head[4..12].try_into()?) == 2, "not a payload.bin");
    let n = u64::from_be_bytes(head[12..20].try_into()?);
    ensure!(n <= 64 * MIB, "manifest is too large");
    let mut out = vec![0; n as usize];
    f.read_exact(&mut out)?;
    Ok(out)
}

/// Bytes of ext4 for a copy of root. Not du: compressed erofs can report the compressed size.
fn ext4_size(root: &Path) -> Result<u64> {
    let mut all = vec![root.to_path_buf()];
    walk(root, &mut all)?;
    let (mut seen, mut total) = (HashSet::new(), 0u64);
    for p in all {
        let st = fs::symlink_metadata(&p)?;
        if seen.insert(st.ino()) {
            total += st.size().div_ceil(4096) * 4096 + 4096;
        }
    }
    Ok(total + total / 10 + 128 * MIB)
}

fn run(cmd: &[&str]) -> Result<()> {
    println!("+ {}", cmd.join(" "));
    let status = Command::new(cmd[0]).args(&cmd[1..]).status().with_context(|| cmd[0].to_string())?;
    ensure!(status.success(), "{} failed: {status}", cmd[0]);
    Ok(())
}

/// Mount as erofs, else as ext4, run `f`, unmount.
fn mounted<T>(dev: &str, mnt: &str, looped: bool, f: impl FnOnce(&Path) -> Result<T>) -> Result<T> {
    fs::create_dir_all(mnt)?;
    let (erofs, ext4) = if looped { ("ro,loop", "ro,loop,noload") } else { ("ro", "ro,noload") };
    if !Command::new("mount").args(["-t", "erofs", "-o", erofs, dev, mnt]).status()?.success() {
        run(&["mount", "-t", "ext4", "-o", ext4, dev, mnt])?;
    }
    let result = f(Path::new(mnt));
    let unmounted = run(&["umount", mnt]);
    let value = result?;
    unmounted?;
    Ok(value)
}

pub fn sky_rip(ota: &str, work: &str, ripper: &str, imgtool: &str) -> Result<()> {
    device::running()?;
    let exe = std::env::current_exe()?;
    let exe = exe.to_str().context("path is not UTF-8")?;
    // the app keeps the scripts apart from the binary, so it passes their folder
    let here = std::env::var("SKY_HERE").context("SKY_HERE (the scripts folder) is not set")?;
    let data = manifest(ota)?;
    let parts = sizes(&data)?;
    // every check of the OTA comes before anything is deleted
    let skipped = unknown(&data)?;
    ensure!(skipped.is_empty(), "the OTA has dynamic partitions this tool does not know: {}", skipped.join(", "));
    ensure!(["system", "vendor"].iter().all(|n| parts.contains_key(*n)),
        "the OTA has no system or vendor: not a full OTA");
    let (img, empty) = (format!("{work}/img"), format!("{work}/empty"));
    let space = format!("{here}/space.sh");
    let images = format!("/data/gsi/test/{}", rom::name());
    // room first, before the old super goes: it is counted as free, for it is deleted below.
    // vendor is there twice for a while, as a file and in the super; its ext4 is larger than the OTA's, so this is a
    // lower limit and the exact check comes later
    let old: u64 = fs::read_dir(&images).into_iter().flatten().flatten()
        .filter(|e| e.file_name().to_string_lossy().starts_with("super.img"))
        .filter_map(|e| e.metadata().ok()).map(|m| m.blocks() * 512).sum();
    let least: u64 = parts.values().sum::<u64>() + parts["vendor"] + 16 * MIB;
    run(&["sh", &space, &(least.saturating_sub(old)).div_ceil(MIB).to_string()])?;
    // a new install always wipes this ROM's old super
    fs::create_dir_all(&images)?;
    fs::create_dir_all(format!("/metadata/gsi/test/{}", rom::name()))?;
    let _ = Command::new(imgtool).arg("unmap").status()?;
    let _ = Command::new(imgtool).args(["delete", "super"]).output()?;
    let all: &[&str] = if std::env::var_os("SKY_HAVE_BOOT").is_some_and(|v| !v.is_empty()) {
        &["vendor"]
    } else {
        &["vendor", "boot", "vendor_boot", "dtbo"]
    };
    let files: Vec<&str> = all.iter().copied().filter(|n| parts.contains_key(*n)).collect();
    let bytes: u64 = files.iter().map(|n| parts[*n]).sum();
    run(&["sh", &space, &bytes.div_ceil(MIB).to_string()])?;
    fs::create_dir(&img)?; // both must be new
    fs::create_dir(&empty)?;
    let threads = std::thread::available_parallelism()?.get().to_string();
    let base = [ripper, "--aera", "--strict", "-t", &threads];
    let names = files.join(",");
    run(&[&base[..], &["-o", &img, "-p", &names, ota]].concat())?;
    let vendor = format!("{img}/vendor.img");
    let vendor_size = mounted(&vendor, "/mnt/sky_size", true, ext4_size)?;

    let mut want = Vec::new();
    for n in PARTITIONS {
        if let Some(&s) = parts.get(n) {
            let s = if n == "vendor" { vendor_size } else { s };
            want.push((n, s.div_ceil(MIB) * MIB));
        }
    }
    let super_mb = (want.iter().map(|w| w.1).sum::<u64>() / MIB + 16).to_string();
    let specs: Vec<String> = want.iter().map(|(n, s)| format!("{n}_a={s}")).collect();
    run(&["sh", &space, &super_mb])?;
    run(&[imgtool, "create", "super", &super_mb])?;

    let written = (|| -> Result<()> {
        let mut cmd = vec![imgtool, "layout"];
        cmd.extend(specs.iter().map(String::as_str));
        run(&cmd)?;
        let direct: Vec<&str> =
            PARTITIONS.iter().copied().filter(|n| *n != "vendor" && parts.contains_key(*n)).collect();
        let mut open = Vec::new();
        for n in &direct {
            let f = fs::OpenOptions::new().read(true).write(true).open(format!("/dev/block/mapper/sky_{n}_a"))?;
            // SAFETY: F_SETFD with 0 clears close-on-exec, so the ripper inherits the descriptor.
            ensure!(unsafe { libc::fcntl(f.as_raw_fd(), libc::F_SETFD, 0) } == 0, "cannot pass a partition to the ripper");
            open.push(f);
        }
        let hash: String = Sha256::digest(&data).iter().map(|b| format!("{b:02x}")).collect();
        let fds: Vec<String> = open.iter().map(|f| f.as_raw_fd().to_string()).collect();
        let list = direct.join(",");
        let mut cmd = base.to_vec();
        cmd.extend(["-o", &empty, "-p", &list, "--aera-manifest", &hash]);
        for fd in &fds {
            cmd.extend(["--aera-block-fd", fd]);
        }
        cmd.push(ota);
        run(&cmd)?;
        drop(open);
        println!("+ sh {here}/vendor_ext4.sh {vendor}");
        let status = Command::new("sh")
            .arg(format!("{here}/vendor_ext4.sh"))
            .arg(&vendor)
            .env("SKYTOOL", exe)
            .status()?;
        ensure!(status.success(), "vendor_ext4.sh failed: {status}");
        for n in &direct {
            // vendor is fixed above; the others may not turn key deletion on
            mounted(&format!("/dev/block/mapper/sky_{n}_a"), "/mnt/sky_props", false, |m| {
                tools::prop_guard(m, false)
            })?;
        }
        Ok(())
    })();
    let unmapped = run(&[imgtool, "unmap"]);
    if written.is_err() || unmapped.is_err() {
        // an unchecked or unsafe super must not stay bootable
        run(&[imgtool, "delete", "super"])?;
    }
    written?;
    unmapped?;
    println!("super written. Patch boot and vendor_boot in {img} before any boot.");
    Ok(())
}

#[cfg(test)]
#[path = "port_tests.rs"]
mod tests;
