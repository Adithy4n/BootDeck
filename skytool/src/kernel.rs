//! kernel-flash: flash a sky kernel zip onto the TEST ROM only. The zip's script is read, never run.
//! Command names and zip layout follow AnyKernel3 by osm0sis @ xda-developers. No AnyKernel3 code is included.
use crate::images::{
    INIT_MARK, LZ4, PARTITIONS, boot_version, cut, has, pad, push_padded, strip_bootconfig, sums, u32le, vendor_layout,
};
use crate::rom_dtb::{self, read, write};
use crate::{ramdisk, tools, trim};
use anyhow::{Context, Result, bail, ensure};
use regex::Regex;
use std::collections::{HashMap, HashSet};
use std::ffi::CString;
use std::io::{Read, Write};
use std::{fs, path::Path, process::Command};

fn cust() -> String {
    std::env::var("SKY_CUST").unwrap_or_else(|_| "/mnt/cust".into())
}
/// The boot.img our Magisk installer keeps from before it patched (magisk/recovery/update-binary).
const CLEAN: &str = "boot.img.nomagisk";
/// One folder for each ROM; the first one keeps the old name.
fn backup() -> String {
    let name = crate::rom::name();
    let tail = if name == "rom" { String::new() } else { format!("_{name}") };
    let to = std::env::var("SKY_DOWNLOAD").unwrap_or_else(|_| "/sdcard/Download".into());
    format!("{to}/sky_kernel_backup{tail}")
}
const PAGE: usize = 4096;
const LIMIT: usize = 0x8000000;
const DLKM: [&str; 2] = ["vendor_dlkm", "system_dlkm"];
const IMAGES: [&str; 3] = ["boot.img", "vendor_boot.img", "dtbo.img"];
const DTBO_MAGIC: &[u8] = b"\xd7\xb7\xab\x1e";

// ---- the zip's script ----

struct Plan {
    /// (target, name in the zip), in the order the script gave them
    files: Vec<(String, String)>,
    removed: Vec<String>,
    messages: Vec<String>,
}

/// One script line as POSIX shell words, with ";" runs as their own words and "#" comments.
fn words(line: &str) -> Option<Vec<String>> {
    let (mut out, mut word, mut started) = (Vec::new(), String::new(), false);
    let mut it = line.chars().peekable();
    let end = |word: &mut String, started: &mut bool, out: &mut Vec<String>| {
        if *started {
            out.push(std::mem::take(word));
            *started = false;
        }
    };
    while let Some(c) = it.next() {
        match c {
            ' ' | '\t' | '\r' => end(&mut word, &mut started, &mut out),
            '#' => break,
            ';' => {
                end(&mut word, &mut started, &mut out);
                let mut run = String::from(";");
                while it.next_if_eq(&';').is_some() {
                    run.push(';');
                }
                out.push(run);
            }
            '\\' => {
                word.push(it.next()?);
                started = true;
            }
            '\'' => {
                started = true;
                loop {
                    match it.next()? {
                        '\'' => break,
                        c => word.push(c),
                    }
                }
            }
            '"' => {
                started = true;
                loop {
                    match it.next()? {
                        '"' => break,
                        '\\' => {
                            let n = it.next()?;
                            if n != '"' && n != '\\' {
                                word.push('\\');
                            }
                            word.push(n);
                        }
                        c => word.push(c),
                    }
                }
            }
            c => {
                word.push(c);
                started = true;
            }
        }
    }
    end(&mut word, &mut started, &mut out);
    Some(out)
}

fn target_file(target: &str) -> &'static str {
    match target {
        "boot" => "boot.img",
        "vendor_boot" => "vendor_boot.img",
        "dtb" => "dtb",
        "dlkm" => "dlkm.cpio",
        "dtbo" => "dtbo.img",
        "vendor_dlkm" => "vendor_dlkm.img",
        "system_dlkm" => "system_dlkm.img",
        _ => "",
    }
}

fn add(plan: &mut Plan, names: &HashSet<String>, target: &str, name: Option<&str>, optional: bool) -> Result<()> {
    let mut name = name.filter(|n| !n.is_empty());
    if name.is_none() && target == "kernel" {
        let found: Vec<&str> = ["Image", "Image.gz", "Image.lz4"].into_iter().filter(|n| names.contains(*n)).collect();
        ensure!(found.len() < 2, "the zip has more than one kernel: {}", found.join(", "));
        name = Some(found.first().copied().unwrap_or("Image"));
    }
    let name = name.unwrap_or_else(|| target_file(target));
    if optional && !names.contains(name) {
        return Ok(());
    }
    ensure!(names.contains(name), "the zip has no file {name}");
    match plan.files.iter().find(|f| f.0 == target) {
        Some(f) => ensure!(f.1 == name, "two different files for {target}"),
        None => plan.files.push((target.into(), name.into())),
    }
    Ok(())
}

fn properties(body: &str, device: &str) -> Result<String> {
    let props: HashMap<&str, &str> = body.lines().filter_map(|l| l.trim().split_once('=')).collect();
    let devices: Vec<&str> = body.lines().filter_map(|l| l.trim().split_once('='))
        .filter(|(k, _)| k.starts_with("device.name"))
        .map(|(k, _)| props[k]).filter(|v| !v.is_empty()).collect();
    ensure!(props.get("do.devicecheck") != Some(&"1") || devices.is_empty() || devices.contains(&device),
        "anykernel.sh is for {}, not {device}", devices.join(", "));
    Ok(props.get("kernel.string").copied().unwrap_or("").to_string())
}

fn anykernel(text: &str, names: &HashSet<String>, device: &str) -> Result<Plan> {
    const MARKERS: [&str; 5] = ["reset_ak", "dump_boot", "split_boot", "unpack_ramdisk", "repack_ramdisk"];
    const SETTINGS: [&str; 9] = ["block", "is_slot_device", "ramdisk_compression", "patch_vbmeta_flag",
        "no_block_display", "slot_select", "no_magisk_check", "no_vbmeta_partition_patch", ""];
    let mut plan = Plan { files: Vec::new(), removed: Vec::new(), messages: Vec::new() };
    let mut text = text.replace("\r\n", "\n");
    let blank = |s: &str| "\n".repeat(s.matches('\n').count());
    let title = Regex::new(r"(?ms)^properties\(\)\s*\{\s*'(.*?)'\s*;?\s*\}")?;
    if let Some(c) = title.captures(&text) {
        plan.messages.push(properties(&c[1], device)?);
        let all = c.get(0).context("no match")?;
        text = format!("{}{}{}", &text[..all.start()], blank(all.as_str()), &text[all.end()..]);
    }
    // boot_attributes() and the like (attributes() in older zips) only set ramdisk permissions, and no ramdisk files are added here
    let attributes = Regex::new(r"(?ms)^(?:boot_|init_boot_|vendor_boot_|vendor_kernel_boot_)?attributes\(\)\s*\{.*?^\}[^\n]*")?;
    let text = attributes.replace_all(&text, |c: &regex::Captures| blank(&c[0]));

    for (number, line) in text.split('\n').enumerate() {
        let at = format!("anykernel.sh line {}: ", number + 1);
        let all = words(line).with_context(|| format!("{at}unmatched quote"))?;
        for cmd in all.split(|w| !w.is_empty() && w.bytes().all(|b| b == b';')) {
            let Some((name, args)) = cmd.split_first() else { continue };
            let (name, args): (&str, Vec<&str>) = (name, args.iter().map(String::as_str).collect());
            if matches!(name, "." | "source") && args == ["tools/ak3-core.sh"] {
                continue;
            }
            if let Some((key, _)) = name.split_once('=')
                && !key.is_empty() && SETTINGS.contains(&key.to_lowercase().as_str()) && args.is_empty()
            {
                continue; // real partition settings: never used here
            }
            if MARKERS.contains(&name) && args.is_empty() {
                continue;
            }
            match (name, args.as_slice()) {
                ("ui_print", _) => plan.messages.extend(args.iter().map(|s| s.to_string())),
                ("abort", _) => bail!("the zip aborted: {}", args.join(" ")),
                ("flash_boot", []) => add(&mut plan, names, "kernel", None, false)?,
                ("write_boot", []) => {
                    let before = plan.files.len();
                    for target in ["kernel", "dtb", "dlkm", "dtbo", "vendor_dlkm", "system_dlkm"] {
                        add(&mut plan, names, target, None, true)?;
                    }
                    ensure!(plan.files.len() > before, "{at}write_boot found no files to flash");
                }
                ("flash_kernel" | "flash_dtb" | "flash_dlkm" | "flash_dtbo", [] | [_]) => {
                    add(&mut plan, names, &name[6..], args.first().copied(), false)?
                }
                ("flash_generic", [t] | [t, _])
                    if ["boot", "vendor_boot", "dtbo", "vendor_dlkm", "system_dlkm"].contains(t) =>
                {
                    add(&mut plan, names, t, args.get(1).copied(), false)?
                }
                ("remove_dlkm", [n]) if DLKM.contains(n) => plan.removed.push(n.to_string()),
                _ => bail!("{at}not supported: {}", cmd.join(" ")),
            }
        }
    }
    plan.removed.sort();
    plan.removed.dedup();
    for n in &plan.removed {
        ensure!(!plan.files.iter().any(|f| &f.0 == n), "anykernel.sh: both flash and remove {n}");
    }
    ensure!(!plan.files.is_empty() || !plan.removed.is_empty(), "anykernel.sh flashes nothing");
    plan.messages.retain(|m| !m.is_empty());
    Ok(plan)
}

// ---- images ----

/// A raw ARM64 Image from Image, Image.gz or Image.lz4, checked like the loader checks it.
pub fn raw_kernel(data: &[u8]) -> Result<Vec<u8>> {
    let data = if data.starts_with(b"\x1f\x8b") {
        let mut d = flate2::bufread::GzDecoder::new(data);
        let mut out = Vec::new();
        (&mut d).take(LIMIT as u64 + 1).read_to_end(&mut out).context("damaged gzip kernel")?;
        ensure!(out.len() <= LIMIT, "the loader does not handle this kernel header or size");
        ensure!(d.into_inner().is_empty(), "gzip kernel is cut short or has data appended");
        out
    } else if data.starts_with(LZ4) {
        ramdisk::unpack(data)?
    } else {
        data.to_vec()
    };
    ensure!(data.len() >= 64 && &data[56..60] == b"ARM\x64", "kernel is not an ARM64 Image");
    let word = |at: usize| -> Result<u64> { Ok(u64::from_le_bytes(data[at..at + 8].try_into()?)) };
    // 0x80000 is pipa's 4.19; sky's loader refuses it
    ensure!(matches!(word(8)?, 0 | 0x80000) && (0x10000..=0x10000000).contains(&word(16)?) && data.len() <= LIMIT,
        "the loader does not handle this kernel header or size");
    Ok(data)
}

fn boot_parts(img: &[u8]) -> Result<&[u8]> {
    boot_version(img)?;
    let (ksize, rsize) = (u32le(img, 8)?, u32le(img, 12)?);
    let ramdisk = cut(img, PAGE + pad(ksize, PAGE), rsize);
    ensure!(ramdisk.len() == rsize, "boot.img is truncated");
    Ok(ramdisk)
}

pub fn replace_kernel(img: &[u8], kernel: &[u8]) -> Result<Vec<u8>> {
    let ramdisk = boot_parts(img)?;
    let mut out = img[..PAGE].to_vec();
    out[8..12].copy_from_slice(&(kernel.len() as u32).to_le_bytes());
    out[1580..1584].fill(0); // old signature no longer matches
    push_padded(&mut out, kernel);
    push_padded(&mut out, ramdisk);
    out.resize(out.len().max(img.len()), 0);
    Ok(out)
}

fn has_patched_init(img: &[u8]) -> Result<bool> {
    Ok(has(&ramdisk::unpack(boot_parts(img)?)?, INIT_MARK))
}

/// May this boot.img go on cust? It needs the patched init. Magisk packs that away: then the ramdisk must be the one that is there now, and
/// the clean image beside it tells which init it holds.
fn check_boot(new: &[u8], old: &[u8], clean: Option<&[u8]>) -> Result<()> {
    let cpio = ramdisk::unpack(boot_parts(new)?)?;
    let same_rooted = || -> Result<bool> {
        Ok(has(&cpio, b".backup/.magisk") && boot_parts(new)? == boot_parts(old)?
            && clean.map(has_patched_init).transpose()?.unwrap_or(false))
    };
    ensure!(has(&cpio, INIT_MARK) || same_rooted()?, "the test boot.img does not have the patched init");
    ensure!(ramdisk::has_prop(&cpio)?, "the test boot.img does not set ro.gsid.image_running=1: run Change init first");
    Ok(())
}

/// The clean image of a rooted ROM with the new kernel too, so that Undo root still works.
fn clean_with(old: &[u8], clean: Option<&[u8]>, kernel: &[u8]) -> Result<Option<Vec<u8>>> {
    match clean {
        Some(c) if has(&ramdisk::unpack(boot_parts(old)?)?, b".backup/.magisk") =>
            Ok(Some(trim::trim_boot(&replace_kernel(c, kernel)?)?)),
        _ => Ok(None),
    }
}

/// Files first, each compared before it takes its place. boot.cfg is last: with old sums a half-written set boots the main ROM.
fn put_files(rom: &str, outputs: &[(&str, &[u8])], cfg_path: &str, text: &str, old_cfg: &str) -> Result<()> {
    for (n, data) in outputs {
        let path = format!("{rom}/{n}");
        let temp = format!("{path}.new");
        let put = write(&temp, data).and_then(|()| {
            ensure!(read(&temp)? == *data, "cust copy of {n} differs");
            Ok(fs::rename(&temp, &path)?)
        });
        if put.is_err() {
            let _ = fs::remove_file(&temp);
        }
        put?;
    }
    if text != old_cfg {
        write(format!("{cfg_path}.new"), text.as_bytes())?;
        ensure!(read(format!("{cfg_path}.new"))? == text.as_bytes(), "cust copy of boot.cfg differs");
        fs::rename(format!("{cfg_path}.new"), cfg_path)?;
    }
    Ok(())
}

struct Entry {
    fields: [usize; 13],
    start: usize,
    data: usize,
    end: usize,
}

fn entry(cpio: &[u8], pos: usize) -> Result<Entry> {
    let head = cut(cpio, pos, 110);
    ensure!(head.len() == 110 && head.starts_with(b"070701"), "damaged cpio");
    let mut fields = [0; 13];
    for (i, v) in fields.iter_mut().enumerate() {
        let hex = std::str::from_utf8(&head[6 + 8 * i..14 + 8 * i]).context("damaged cpio")?;
        *v = usize::from_str_radix(hex, 16).context("damaged cpio")?;
    }
    let data = pos + pad(110 + fields[11], 4);
    ensure!(data + fields[6] <= cpio.len(), "truncated cpio");
    Ok(Entry { fields, start: pos, data, end: data + pad(fields[6], 4) })
}

fn entry_name<'a>(cpio: &'a [u8], e: &Entry) -> &'a [u8] {
    cut(cpio, e.start + 110, e.fields[11].saturating_sub(1))
}

/// The data of /init in a cpio archive.
fn cpio_init(cpio: &[u8]) -> Result<&[u8]> {
    let mut pos = 0;
    while pos < cpio.len() {
        if cpio[pos] == 0 {
            pos += 1;
            continue;
        }
        let e = entry(cpio, pos)?;
        if [&b"init"[..], b"./init", b"/init"].contains(&entry_name(cpio, &e)) {
            return Ok(&cpio[e.data..e.data + e.fields[6]]);
        }
        pos = e.end;
    }
    bail!("the ramdisk has no /init")
}

/// A whole boot.img for the test ROM. It gets the property, and the old test boot's init if it has none.
fn new_boot(img: &[u8], old: &[u8]) -> Result<Vec<u8>> {
    let cpio = ramdisk::unpack(boot_parts(img)?)?;
    let kernel = raw_kernel(cut(img, PAGE, u32le(img, 8)?))?;
    let mut out = replace_kernel(img, &kernel)?;
    if !has(&cpio, INIT_MARK) {
        ensure!(has_patched_init(old)?, "neither boot.img has the patched init");
        let old_cpio = ramdisk::unpack(boot_parts(old)?)?;
        let init = cpio_init(&old_cpio)?;
        out.resize(out.len() + pad(init.len(), PAGE), 0);
        out = ramdisk::patch(&out, init)?;
        println!("NOTE: kept the patched init. It must match the new boot.img's Android version.");
    } else if !ramdisk::has_prop(&cpio)? {
        out.resize(out.len() + (32 << 20), 0);
        out = ramdisk::patch(&out, cpio_init(&cpio)?)?;
        let size = PAGE + pad(u32le(&out, 8)?, PAGE) + pad(u32le(&out, 12)?, PAGE);
        out.truncate(size);
    }
    Ok(out)
}

/// The number of device trees in a vendor_boot dtb section.
fn trees(dtb: &[u8]) -> Result<usize> {
    let (mut pos, mut count) = (0, 0);
    while pos < dtb.len() {
        ensure!(dtb[pos..].starts_with(b"\xd0\x0d\xfe\xed") && pos + 8 <= dtb.len(), "not a dtb");
        let size = u32::from_be_bytes(dtb[pos + 4..pos + 8].try_into()?) as usize;
        ensure!(size >= 40 && size <= dtb.len() - pos, "dtb is cut short");
        pos += size;
        count += 1;
    }
    ensure!(count > 0, "dtb is empty");
    Ok(count)
}

struct VendorBoot {
    header: Vec<u8>,
    /// (table entry, fragment). v3 has one fragment and no table: its entry is empty
    frags: Vec<(Vec<u8>, Vec<u8>)>,
    dtb: Vec<u8>,
    bootconfig: Vec<u8>,
}

fn dlkm_count(v: &VendorBoot) -> Result<usize> {
    let mut n = 0;
    for f in v.frags.iter().filter(|f| !f.0.is_empty()) {
        n += usize::from(u32le(&f.0, 8)? == 3);
    }
    Ok(n)
}

fn vendor_read(img: &[u8]) -> Result<VendorBoot> {
    let l = vendor_layout(img)?;
    let (at, vsize, dtb_at, dsize) = (l.ramdisk, l.rsize, l.dtb, l.dsize);
    let (table_at, tsize, bc_at, bsize) = (l.table, l.tsize, l.bootconfig, l.bsize);
    if l.version == 3 {
        return Ok(VendorBoot {
            header: cut(img, 0, at).to_vec(),
            frags: vec![(Vec::new(), img[at..at + vsize].to_vec())],
            dtb: img[dtb_at..dtb_at + dsize].to_vec(),
            bootconfig: Vec::new(),
        });
    }
    let (count, esize) = (u32le(img, 2116)?, u32le(img, 2120)?);
    ensure!(count > 0 && esize >= 108 && count.checked_mul(esize) == Some(tsize) && bc_at + bsize <= img.len(),
        "vendor_boot is truncated or has a bad ramdisk table");
    let mut frags = Vec::new();
    for i in 0..count {
        let e = img[table_at + i * esize..table_at + (i + 1) * esize].to_vec();
        let (size, offset) = (u32le(&e, 0)?, u32le(&e, 4)?);
        ensure!(offset + size <= vsize, "vendor_boot ramdisk table points outside");
        frags.push((e, img[at + offset..at + offset + size].to_vec()));
    }
    Ok(VendorBoot {
        header: cut(img, 0, at).to_vec(),
        frags,
        dtb: img[dtb_at..dtb_at + dsize].to_vec(),
        bootconfig: img[bc_at..bc_at + bsize].to_vec(),
    })
}

fn vendor_write(mut v: VendorBoot, length: usize) -> Result<Vec<u8>> {
    let (mut ramdisk, mut table) = (Vec::new(), Vec::new());
    for (e, data) in &mut v.frags {
        if !e.is_empty() {
            e[..4].copy_from_slice(&(data.len() as u32).to_le_bytes());
            e[4..8].copy_from_slice(&(ramdisk.len() as u32).to_le_bytes());
        }
        ramdisk.extend_from_slice(data);
        table.extend_from_slice(e);
    }
    ensure!(v.header.len() >= 2112, "vendor_boot header is too short");
    v.header[24..28].copy_from_slice(&(ramdisk.len() as u32).to_le_bytes());
    let mut out = v.header;
    for part in [&ramdisk, &v.dtb, &table, &v.bootconfig] {
        push_padded(&mut out, part);
    }
    out.resize(out.len().max(length), 0);
    Ok(out)
}

/// A whole vendor_boot for the test ROM, checked and with the panic target key removed.
fn whole_vendor_boot(img: &[u8]) -> Result<Vec<u8>> {
    let v = vendor_read(img)?;
    ensure!(u32le(img, 8)? == 3 || dlkm_count(&v)? == 1, "vendor_boot needs exactly one dlkm ramdisk (sky needs it)");
    trees(&v.dtb)?;
    ensure!(u32le(img, 24)? <= LIMIT, "vendor ramdisk is too large for the loader");
    strip_bootconfig(img.to_vec())
}

/// fstab text without the lines that mount /NAME.
fn drop_mounts(text: &[u8], names: &[String]) -> Vec<u8> {
    let gone: Vec<String> = names.iter().map(|n| format!("/{n}")).collect();
    text.split_inclusive(|&b| b == b'\n' || b == b'\r')
        .filter(|l| {
            let mut f = l.split(|b: &u8| matches!(b, b' ' | 9..=13)).filter(|w| !w.is_empty());
            match (f.next(), f.next()) {
                (Some(first), Some(mount)) => first.starts_with(b"#") || !gone.iter().any(|g| g.as_bytes() == mount),
                _ => true,
            }
        })
        .flatten()
        .copied()
        .collect()
}

/// The same for every fstab file inside a cpio archive.
fn cpio_drop_mounts(cpio: &[u8], names: &[String]) -> Result<Vec<u8>> {
    let (mut out, mut pos) = (Vec::new(), 0);
    while pos < cpio.len() {
        if cpio[pos] == 0 {
            out.push(0);
            pos += 1;
            continue;
        }
        let mut e = entry(cpio, pos)?;
        let base = entry_name(cpio, &e).rsplit(|&b| b == b'/').next().unwrap_or_default();
        if base.starts_with(b"fstab") && e.fields[1] & 0o170000 == 0o100000 {
            let new = drop_mounts(&cpio[e.data..e.data + e.fields[6]], names);
            e.fields[6] = new.len();
            out.extend_from_slice(b"070701");
            for v in e.fields {
                out.extend_from_slice(format!("{v:08X}").as_bytes());
            }
            out.extend_from_slice(&cpio[pos + 110..e.data]);
            out.extend_from_slice(&new);
            out.resize(out.len() + pad(new.len(), 4) - new.len(), 0);
        } else {
            out.extend_from_slice(cut(cpio, pos, e.end - pos));
        }
        pos = e.end;
    }
    Ok(out)
}

/// Swap the dlkm fragment and/or the dtb, take removed partitions out of the ramdisk fstabs.
fn new_vendor_boot(img: &[u8], dlkm: Option<&[u8]>, removed: &[String], new_dtb: Option<&[u8]>) -> Result<Vec<u8>> {
    let mut v = vendor_read(img)?;
    if !removed.is_empty() {
        for f in &mut v.frags {
            let old = ramdisk::unpack(&f.1)?;
            let new = cpio_drop_mounts(&old, removed)?;
            if new != old {
                f.1 = ramdisk::pack_like(&f.1, &new)?;
            }
        }
    }
    if let Some(d) = dlkm {
        ensure!(u32le(img, 8)? == 4, "this vendor_boot (v3) has no separate dlkm ramdisk: flash a whole vendor_boot.img");
        let found = dlkm_count(&v)?;
        ensure!(found == 1, "vendor_boot needs exactly one dlkm ramdisk, found {found}");
        let d = if d.starts_with(b"070701") { ramdisk::pack(d) } else { d.to_vec() };
        ensure!(ramdisk::unpack(&d)?.starts_with(b"070701"), "the dlkm ramdisk is not a cpio archive");
        for f in &mut v.frags {
            if u32le(&f.0, 8)? == 3 {
                f.1 = d.clone();
            }
        }
    }
    if let Some(d) = new_dtb {
        let count = trees(d)?;
        match trees(&v.dtb) {
            Ok(old) if old != count => println!("WARNING: the new dtb has {count} trees, the old one {old}."),
            Ok(_) => {}
            Err(_) => println!("WARNING: the old dtb could not be read; replacing it."),
        }
        v.dtb = d.to_vec();
        ensure!(v.header.len() >= 2104, "vendor_boot header is too short");
        v.header[2100..2104].copy_from_slice(&(d.len() as u32).to_le_bytes());
    }
    let out = vendor_write(v, img.len())?;
    ensure!(u32le(&out, 24)? <= LIMIT, "vendor ramdisk is too large for the loader");
    Ok(out)
}

fn fs_type(head: &[u8]) -> Option<&'static str> {
    if head.get(1024..1028) == Some(b"\xe2\xe1\xf5\xe0") {
        Some("erofs")
    } else if head.get(1080..1082) == Some(b"\x53\xef") {
        Some("ext4")
    } else {
        None
    }
}

/// Refresh the sum_ lines of this ROM's entry. Lines that are not there are not added.
fn new_cfg(text: &str, values: &[(&str, u32)]) -> String {
    let name = crate::rom::name();
    let (mut out, mut rom) = (String::new(), false);
    for line in text.split_inclusive('\n') {
        let f: Vec<&str> = line.split_whitespace().collect();
        if f.first() == Some(&"entry") {
            rom = f[1..] == [name.as_str()];
        } else if rom && let Some((k, v)) = f.first().and_then(|k| values.iter().find(|v| v.0 == *k)) {
            out.push_str(&format!("  {k:<12} {v:08X}\n"));
            continue;
        }
        out.push_str(line);
    }
    out
}

// ---- phone only below ----

fn sh(cmd: &[&str]) -> Result<String> {
    println!("+ {}", cmd.join(" "));
    std::io::stdout().flush()?;
    let out = Command::new(cmd[0]).args(&cmd[1..]).stderr(std::process::Stdio::inherit()).output()
        .with_context(|| cmd[0].to_string())?;
    ensure!(out.status.success(), "{} failed: {}", cmd[0], out.status);
    Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
}

/// Bytes free for us on the file system that holds `path`.
fn free(path: &str) -> Result<u64> {
    let p = CString::new(path)?;
    // SAFETY: a zeroed statvfs is a valid output buffer, and the path is NUL terminated.
    let mut st: libc::statvfs = unsafe { std::mem::zeroed() };
    ensure!(unsafe { libc::statvfs(p.as_ptr(), &mut st) } == 0, "statvfs {path}: {}", std::io::Error::last_os_error());
    Ok(st.f_bavail as u64 * st.f_frsize as u64)
}

/// Edit the fstab inside the test vendor (ext4, made by vendor_ext4.sh). Same inode, so labels stay.
fn vendor_fstabs(vendor_img: &str, mnt: &str, names: &[String]) -> Result<()> {
    fs::create_dir_all(mnt)?;
    sh(&["mount", "-t", "ext4", "-o", "rw,loop", vendor_img, mnt])?;
    let edit = || -> Result<()> {
        for e in fs::read_dir(Path::new(mnt).join("etc"))? {
            let e = e?;
            if e.file_name().to_string_lossy().starts_with("fstab") && !e.file_type()?.is_symlink() {
                let new = drop_mounts(&read(e.path())?, names);
                fs::write(e.path(), new)?;
            }
        }
        Ok(())
    };
    let result = edit();
    sh(&["umount", mnt])?;
    result
}

struct Tools<'a> {
    imgtool: &'a str,
    lpunpack: &'a str,
    lpmake: &'a str,
}

/// Unpack the test super, change the dlkm partitions, pack a new one. Changes nothing yet.
fn build_super(files: &HashMap<String, Vec<u8>>, removed: &[String], work: &str, t: &Tools) -> Result<String> {
    let parts = format!("{work}/parts");
    fs::create_dir_all(&parts)?;
    sh(&[t.imgtool, "unmap"])?;
    let mapped = sh(&[t.imgtool, "map", "super"])?;
    let dev = mapped.lines().last().context("imgtool map printed no device")?;
    let unpacked = (|| -> Result<()> {
        let size: u64 = sh(&["blockdev", "--getsize64", dev])?.parse()?;
        let (have, want) = (free(work)?, 2 * size + (8 << 30));
        ensure!(have > want, "/data needs {} MiB free, has {} MiB", want >> 20, have >> 20);
        sh(&[t.lpunpack, dev, &parts])?;
        Ok(())
    })();
    sh(&[t.imgtool, "unmap-image", "super"])?;
    unpacked?;
    let mut names = fs::read_dir(&parts)?.map(|e| Ok(e?.file_name().to_string_lossy().into_owned()))
        .collect::<Result<Vec<String>>>()?;
    names.sort();
    for name in names {
        let path = format!("{parts}/{name}");
        if name.ends_with("_b.img") && fs::metadata(&path)?.len() == 0 {
            fs::remove_file(&path)?;
            continue;
        }
        let base = name.strip_suffix("_a.img").filter(|b| PARTITIONS.contains(b))
            .with_context(|| format!("unexpected partition in test super: {name}"))?;
        fs::rename(&path, format!("{parts}/{base}.img"))?;
    }
    for n in DLKM {
        let path = format!("{parts}/{n}.img");
        if removed.iter().any(|r| r == n) && Path::new(&path).exists() {
            fs::remove_file(&path)?;
        }
        let Some(new) = files.get(n) else { continue };
        let kind = fs_type(cut(new, 0, 2048))
            .with_context(|| format!("{n} image must be a raw (not sparse) erofs or ext4 image"))?;
        if Path::new(&path).exists() {
            let mut head = Vec::new();
            fs::File::open(&path)?.take(2048).read_to_end(&mut head)?;
            let old = fs_type(&head);
            ensure!(old == Some(kind), "{n} is {kind} but the ROM uses {}: the fstab would not mount it",
                old.unwrap_or("an unknown file system"));
        } else {
            println!("WARNING: the ROM had no {n}. Its fstab must already list it, or it is not mounted.");
        }
        write(&path, new)?;
    }
    if !removed.is_empty() {
        vendor_fstabs(&format!("{parts}/vendor.img"), &format!("{work}/mnt"), removed)?;
    }
    let output = format!("{work}/super.img");
    let mut cmd = tools::super_command(&parts, &output)?;
    cmd[0] = t.lpmake.to_string();
    sh(&cmd.iter().map(String::as_str).collect::<Vec<_>>())?;
    fs::remove_dir_all(&parts)?;
    Ok(output)
}

type NewTree = (Vec<u8>, Vec<u8>, String);

/// rom.dtb, main.drop and boot.cfg for the new images, matched to this board like Flash ROM does.
fn rebuild_tree(new: &mut [Vec<u8>; 3], cfg: &str, work: &str, merge_dt: &str) -> Result<NewTree> {
    let hand = rom_dtb::by_hand_in(cfg)?;
    let bc = rom_dtb::boot_args(None)?;
    let main_vb = read(rom_dtb::slot_partition("vendor_boot")?)?;
    let main_dtbo = match hand {
        Some(_) => None,
        None => Some(read(rom_dtb::slot_partition("dtbo")?)?),
    };
    let drop = rom_dtb::main_drop(&read(rom_dtb::slot_partition("boot")?)?, &main_vb, &bc)?;
    let main = main_dtbo.as_deref().map(|d| (main_vb.as_slice(), d));
    let (n, m, base, over) = rom_dtb::pick(&new[1], &new[2], main, &bc, hand)?;
    let data = rom_dtb::build(&base, &over, merge_dt, &format!("{work}/rom.dtb"), None)?;
    println!("device tree: the ROM's DTB {n} and overlay {m}");
    (new[1], new[2]) = rom_dtb::trimmed(&new[1], &new[2], n, m)?;
    let cfg = rom_dtb::set_tree(cfg, &rom_dtb::tree_lines(&data, &drop, hand))?;
    Ok((data, drop, cfg))
}

struct Change<'a> {
    plan: Plan,
    files: HashMap<String, Vec<u8>>,
    work: &'a str,
    yes: bool,
}

/// Everything that happens while cust is mounted.
fn update(c: &Change, t: &Tools) -> Result<()> {
    let (files, removed) = (&c.files, &c.plan.removed);
    let has = |k: &str| files.contains_key(k);
    let rom = format!("{}{}", cust(), crate::rom::dir());
    let cfg_path = format!("{}/multiboot/boot.cfg", cust());
    let load = |n: &str| read(format!("{rom}/{n}"));
    let old = [load(IMAGES[0])?, load(IMAGES[1])?, load(IMAGES[2])?];
    let old_cfg = String::from_utf8(read(&cfg_path)?)?;
    let clean = load(CLEAN).ok();
    let mut new_clean = None;
    let mut new = old.clone();
    // whole images first, then the parts on top of them
    if let Some(f) = files.get("boot") {
        new[0] = new_boot(f, &old[0])?;
    }
    if let Some(f) = files.get("kernel") {
        let kernel = raw_kernel(f)?;
        new[0] = replace_kernel(&new[0], &kernel)?;
        new_clean = clean_with(&new[0], clean.as_deref(), &kernel)?;
    }
    check_boot(&new[0], &old[0], clean.as_deref())?;
    if let Some(f) = files.get("vendor_boot") {
        new[1] = whole_vendor_boot(f)?;
    }
    if !removed.is_empty() || has("dlkm") || has("dtb") {
        new[1] = new_vendor_boot(&new[1], files.get("dlkm").map(Vec::as_slice), removed,
            files.get("dtb").map(Vec::as_slice))?;
    }
    if let Some(f) = files.get("dtbo") {
        ensure!(f.starts_with(DTBO_MAGIC), "not a dtbo image");
        new[2] = f.clone();
    }
    if (has("boot") || has("kernel")) && !(has("dlkm") || has("vendor_boot")) {
        println!("NOTE: the dlkm ramdisk is unchanged. Its modules must match the new kernel.");
    }
    if new[0] != old[0] {
        new[0] = trim::trim_boot(&new[0])?;
    }
    let mut text = new_cfg(&old_cfg, &sums(&new[0], &new[1])?);
    let changed: Vec<usize> = (0..3).filter(|&i| new[i] != old[i]).collect();
    let mut tree = None;
    if !changed.is_empty()
        && let Some(merge_dt) = std::env::var("SKY_MERGE_DT").ok().filter(|v| !v.is_empty())
    {
        // before anything is written
        let (data, drop, cfg) = rebuild_tree(&mut new, &text, c.work, &merge_dt)?;
        text = cfg;
        tree = Some((data, drop));
    }
    let need: u64 = changed.iter().map(|&i| new[i].len() as u64).sum::<u64>() + new_clean.as_ref().map_or(0, |c| c.len() as u64) + (1 << 20);
    ensure!(free(&cust())? > need, "cust is too full");

    let mut image = None;
    if !removed.is_empty() || DLKM.iter().any(|n| has(n)) {
        image = Some(build_super(files, removed, c.work, t)?);
    }

    if !c.yes {
        print!("Type FLASH to write the test ROM: ");
        std::io::stdout().flush()?;
        let mut answer = String::new();
        std::io::stdin().read_line(&mut answer)?;
        ensure!(answer.trim_end_matches('\n') == "FLASH", "cancelled, nothing written");
    }
    let backup = backup();
    fs::create_dir_all(&backup)?;
    for (i, n) in IMAGES.iter().enumerate() {
        write(format!("{backup}/{n}"), &old[i])?;
    }
    write(format!("{backup}/boot.cfg"), old_cfg.as_bytes())?;
    println!("old cust files saved in {backup}");
    // super first: if it fails, cust is untouched and the test ROM has no super to boot
    if let Some(image) = &image {
        sh(&[t.imgtool, "delete", "super"])?;
        let written = sh(&[t.imgtool, "write", "super", image])
            .and_then(|_| sh(&[t.imgtool, "verify", "super", image]));
        if let Err(e) = written {
            sh(&[t.imgtool, "delete", "super"])?; // never leave a bad super to boot from
            return Err(e);
        }
    }
    let mut outputs: Vec<(&str, &[u8])> = changed.iter().map(|&i| (IMAGES[i], new[i].as_slice())).collect();
    if let Some(c) = &new_clean {
        outputs.push((CLEAN, c));
    }
    if let Some((data, drop)) = &tree {
        for (name, bytes) in [("rom.dtb", data), ("main.drop", drop)] {
            if Path::new(&format!("{rom}/{name}")).exists() {
                write(format!("{backup}/{name}"), &load(name)?)?;
            }
            outputs.push((name, bytes));
        }
    }
    put_files(&rom, &outputs, &cfg_path, &text, &old_cfg)?;
    if tree.is_some() {
        println!("rom.dtb and main.drop rebuilt from the new images.");
    } else if has("dtb") || has("dtbo") || has("vendor_boot") {
        println!("WARNING: the device tree was not rebuilt (no merge tool). Run tools/sky_flash.sh.");
    }
    Ok(())
}

/// Make `work` an empty folder. It is deleted with everything in it, so a folder given by hand
/// must be new or empty; only our own two names may hold the rest of a stopped run.
fn clear_work(work: &str) -> Result<()> {
    let path = Path::new(work);
    let ours = path.file_name().is_some_and(|n| n == "kernel_work" || n == "sky_kernel");
    if path.exists() {
        ensure!(ours || fs::read_dir(path)?.next().is_none(), "{work} is not empty; give a new folder");
        fs::remove_dir_all(path).with_context(|| work.to_string())?;
    }
    Ok(fs::create_dir_all(path)?)
}

/// The plan of a zip and the files it names. Nothing else in it is looked at.
fn open_zip(zip_path: &str, device: &str) -> Result<(Plan, HashMap<String, Vec<u8>>)> {
    let file = fs::File::open(zip_path).with_context(|| zip_path.to_string())?;
    let mut z = zip::ZipArchive::new(file)?;
    let names: HashSet<String> = z.file_names().map(str::to_string).collect();
    ensure!(names.contains("anykernel.sh"), "not an AnyKernel3 zip: there is no anykernel.sh at its root");
    let mut member = |name: &str| -> Result<Vec<u8>> {
        let mut out = Vec::new();
        z.by_name(name)?.read_to_end(&mut out)?;
        Ok(out)
    };
    let script = member("anykernel.sh")?;
    let script = String::from_utf8_lossy(&script);
    let plan = anykernel(&script, &names, device)?;
    let mut files = HashMap::new();
    for (target, name) in &plan.files {
        files.insert(target.clone(), member(name)?);
    }
    println!("AnyKernel3 zip. AnyKernel3 is by osm0sis @ xda-developers.");
    for m in &plan.messages {
        println!("{m}");
    }
    for (target, name) in &plan.files {
        println!("flash {target} from {name}");
    }
    for n in &plan.removed {
        println!("remove {n}");
    }
    Ok((plan, files))
}

fn flash(zip_path: &str, work: &str, t: &Tools, yes: bool) -> Result<()> {
    let device = crate::device::running()?.name;
    ensure!(sh(&["getprop", "ro.boot.sky_loader"])?.is_empty(),
        "you are in the test boot; reboot to the main ROM (Volume Up)");
    let (plan, files) = open_zip(zip_path, device)?;
    clear_work(work)?;
    let cust = cust();
    fs::create_dir_all(&cust)?;
    let node = std::env::var("SKY_CUST_DEV").unwrap_or_else(|_| "/dev/block/by-name/cust".into());
    sh(&["mount", "-t", "ext4", &node, &cust])?;
    let result = update(&Change { plan, files, work, yes }, t);
    // SAFETY: sync takes no arguments and cannot fail.
    unsafe { libc::sync() };
    let unmounted = sh(&["umount", &cust]);
    let _ = fs::remove_dir_all(work);
    result?;
    unmounted?;
    println!("Kernel zip flashed to the test ROM.");
    Ok(())
}

pub fn run(args: &[&str]) -> Result<()> {
    let yes = args.contains(&"--yes");
    let args: Vec<&str> = args.iter().copied().filter(|a| *a != "--yes").collect();
    let (zip, work, imgtool, lpunpack, lpmake) = match args.as_slice() {
        [zip] => (*zip, "/data/local/tmp/sky_kernel", "imgtool", "lpunpack", "lpmake"),
        [zip, work, imgtool, lpunpack, lpmake] => (*zip, *work, *imgtool, *lpunpack, *lpmake),
        _ => bail!("usage: kernel-flash [--yes] ZIP [WORKDIR IMGTOOL LPUNPACK LPMAKE]"),
    };
    flash(zip, work, &Tools { imgtool, lpunpack, lpmake }, yes)
}

#[path = "kernel_inside.rs"]
pub mod inside;

#[cfg(test)]
#[path = "kernel_tests.rs"]
mod tests;
