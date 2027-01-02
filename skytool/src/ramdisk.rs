//! patch-ramdisk and check.
use crate::images::{INIT_MARK, LZ4, boot_version, cut, has, is_space, key_of, pad, u32le};
use anyhow::{Context, Result, bail, ensure};
use std::{collections::HashMap, io::{Read, Write}};

const PAGE: usize = 4096;
const GZIP: &[u8] = b"\x1f\x8b";
/// Largest unpacked size taken from a gzip stream.
const LIMIT: u64 = 256 << 20;
const BLOCK: usize = 8 << 20;
const PROP_FILE: &str = "system/etc/ramdisk/build.prop";
const PROPS: [(&str, &str); 2] = [("ro.gsid.image_running", "1"), ("persist.sys.disable_rescue", "true")];

fn with_prop(text: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    // \r\n gives one empty piece after \r: skip the \n of the pair first
    let mut rest = text;
    while !rest.is_empty() {
        let end = rest.iter().position(|&b| b == b'\n' || b == b'\r').unwrap_or(rest.len());
        let line = &rest[..end];
        let skip = if rest[end..].starts_with(b"\r\n") { 2 } else { 1 };
        rest = &rest[(end + skip).min(rest.len())..];
        let key = key_of(line);
        if !PROPS.iter().any(|p| p.0.as_bytes() == key) {
            out.extend_from_slice(line);
            out.push(b'\n');
        }
    }
    for (k, v) in PROPS {
        out.extend_from_slice(format!("{k}={v}\n").as_bytes());
    }
    out
}

/// Replace the data of every regular file called `name`. Returns the cpio and the count.
pub(crate) fn rewrite(cpio: &[u8], name: &str, mut change: impl FnMut(&[u8]) -> Vec<u8>) -> Result<(Vec<u8>, usize)> {
    let (mut out, mut pos, mut found) = (Vec::with_capacity(cpio.len()), 0, 0);
    while pos < cpio.len() {
        if cpio[pos] == 0 {
            out.push(0);
            pos += 1;
            continue;
        }
        let head = cut(cpio, pos, 110);
        ensure!(head.len() == 110 && head.starts_with(b"070701"), "damaged cpio");
        let mut f = [0u32; 13];
        for (i, v) in f.iter_mut().enumerate() {
            let hex = std::str::from_utf8(&head[6 + 8 * i..14 + 8 * i]).context("damaged cpio")?;
            *v = u32::from_str_radix(hex, 16).context("damaged cpio")?;
        }
        let (size, namelen) = (f[6] as usize, f[11] as usize);
        let data = pos + pad(110 + namelen, 4);
        let end = data + pad(size, 4);
        ensure!(data + size <= cpio.len(), "truncated cpio");
        let entry = cut(cpio, pos + 110, namelen.saturating_sub(1));
        let bare = entry.strip_prefix(b"./").or_else(|| entry.strip_prefix(b"/")).unwrap_or(entry);
        if bare == name.as_bytes() {
            ensure!(f[1] & 0o170000 == 0o100000, "/{name} is not a regular file");
            let new = change(&cpio[data..data + size]);
            f[6] = new.len() as u32;
            out.extend_from_slice(b"070701");
            for v in f {
                out.extend_from_slice(format!("{v:08X}").as_bytes());
            }
            out.extend_from_slice(&cpio[pos + 110..data]);
            out.extend_from_slice(&new);
            out.resize(out.len() + pad(new.len(), 4) - new.len(), 0);
            found += 1;
        } else {
            out.extend_from_slice(&cpio[pos..end.min(cpio.len())]);
        }
        pos = end;
    }
    Ok((out, found))
}

/// True if the last build.prop in the ramdisk sets the properties.
pub(crate) fn has_prop(cpio: &[u8]) -> Result<bool> {
    let words = |t: &[u8]| t.split(is_space).filter(|w| !w.is_empty()).map(<[u8]>::to_vec).collect::<Vec<_>>();
    let mut last = false;
    rewrite(cpio, PROP_FILE, |text| {
        last = words(&with_prop(text)) == words(text);
        text.to_vec()
    })?;
    Ok(last)
}

fn byte(src: &[u8], i: &mut usize) -> Result<u8> {
    let b = *src.get(*i).context("damaged lz4: block ends early")?;
    *i += 1;
    Ok(b)
}

fn length(src: &[u8], i: &mut usize, mut v: usize) -> Result<usize> {
    if v == 15 {
        loop {
            let c = byte(src, i)?;
            v += c as usize;
            if c != 255 { break; }
        }
    }
    Ok(v)
}

fn unblock(src: &[u8]) -> Result<Vec<u8>> {
    let (mut out, mut i) = (Vec::new(), 0);
    while i < src.len() {
        let token = byte(src, &mut i)? as usize;
        let lit = length(src, &mut i, token >> 4)?;
        out.extend_from_slice(src.get(i..i + lit).context("damaged lz4: literals past the end")?);
        i += lit;
        if i == src.len() { break; }
        let off = byte(src, &mut i)? as usize | (byte(src, &mut i)? as usize) << 8;
        let size = length(src, &mut i, token & 15)? + 4;
        ensure!(off != 0 && off <= out.len() && out.len() + size <= BLOCK, "damaged lz4: bad match");
        for _ in 0..size {
            out.push(out[out.len() - off]);
        }
    }
    ensure!(out.len() <= BLOCK, "damaged lz4: block too large");
    Ok(out)
}

fn extra(out: &mut Vec<u8>, v: usize) {
    if v >= 15 {
        out.resize(out.len() + (v - 15) / 255, 255);
        out.push(((v - 15) % 255) as u8);
    }
}

/// One sequence: literals, then a match as (offset, size) unless it is the last.
fn emit(out: &mut Vec<u8>, lit: &[u8], m: Option<(usize, usize)>) {
    let code = m.map_or(0, |(_, size)| size - 4);
    out.push((lit.len().min(15) << 4 | code.min(15)) as u8);
    extra(out, lit.len());
    out.extend_from_slice(lit);
    if let Some((off, _)) = m {
        out.extend_from_slice(&(off as u16).to_le_bytes());
        extra(out, code);
    }
}

/// A greedy compressor; tests/test_ramdisk.sh fixes its output bytes.
fn block(src: &[u8]) -> Vec<u8> {
    let (n, mut out, mut anchor, mut i) = (src.len(), Vec::new(), 0, 0);
    let mut seen: HashMap<&[u8], usize> = HashMap::new();
    while i + 12 < n {
        let Some(j) = seen.insert(&src[i..i + 4], i).filter(|&j| i - j <= 65535) else {
            i += 1 + ((i - anchor) >> 6);
            continue;
        };
        let (mut size, limit) = (4, n - 5 - i);
        while size + 32 <= limit && src[i + size..i + size + 32] == src[j + size..j + size + 32] {
            size += 32;
        }
        while size < limit && src[i + size] == src[j + size] {
            size += 1;
        }
        emit(&mut out, &src[anchor..i], Some((i - j, size)));
        i += size;
        anchor = i;
    }
    emit(&mut out, &src[anchor..], None);
    out
}

pub(crate) fn pack(data: &[u8]) -> Vec<u8> {
    let mut out = LZ4.to_vec();
    for chunk in data.chunks(BLOCK) {
        let c = block(chunk);
        out.extend_from_slice(&(c.len() as u32).to_le_bytes());
        out.extend_from_slice(&c);
    }
    out
}

/// A ramdisk or kernel: lz4 legacy, or gzip (pipa).
pub(crate) fn unpack(data: &[u8]) -> Result<Vec<u8>> {
    if data.starts_with(GZIP) {
        let mut out = Vec::new();
        flate2::bufread::GzDecoder::new(data).take(LIMIT + 1).read_to_end(&mut out).context("damaged gzip")?;
        ensure!(out.len() as u64 <= LIMIT, "the ramdisk is too large");
        return Ok(out);
    }
    ensure!(data.starts_with(LZ4), "not lz4 legacy or gzip");
    let (mut out, mut i) = (Vec::new(), 4);
    while i < data.len() {
        if data[i..].starts_with(LZ4) {
            i += 4;
            continue;
        }
        let size = u32le(data, i).context("damaged lz4: short block header")?;
        i += 4;
        if size == 0 || i + size > data.len() {
            bail!("damaged lz4: bad block size");
        }
        out.extend(unblock(&data[i..i + size])?);
        i += size;
    }
    Ok(out)
}

/// Compress `cpio` the way `old` was: a ROM's kernel need not have the other format built in.
pub(crate) fn pack_like(old: &[u8], cpio: &[u8]) -> Result<Vec<u8>> {
    if !old.starts_with(GZIP) {
        return Ok(pack(cpio));
    }
    let mut z = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
    z.write_all(cpio)?;
    Ok(z.finish()?)
}

/// Add PROP_FILE in front of the archive's end mark, with every folder above it: the kernel drops a file whose
/// folder is missing, and says nothing. A folder that is there already stays as it is.
fn add_prop_file(cpio: &[u8], build: Option<&str>) -> Result<Vec<u8>> {
    const END: &[u8] = b"TRAILER!!!\0";
    let at = cpio.windows(END.len()).rposition(|w| w == END).and_then(|p| p.checked_sub(110)).context("damaged cpio: no end")?;
    ensure!(at % 4 == 0 && cpio[at..].starts_with(b"070701"), "damaged cpio");
    let mut out = cpio[..at].to_vec();
    // the ROM's own name for this line: init_of (boot logging) reads it back
    let text = with_prop(build.map(|b| format!("ro.bootimage.build.id={b}\n")).unwrap_or_default().as_bytes());
    let folders = PROP_FILE.match_indices('/').map(|(i, _)| (&PROP_FILE[..i], 0o040755, &b""[..]));
    for (i, (name, mode, data)) in folders.chain([(PROP_FILE, 0o100644, &text[..])]).enumerate() {
        out.extend_from_slice(b"070701");
        // inode numbers no other entry has
        for v in [0x7fff_0000 + i, mode, 0, 0, 1, 0, data.len(), 0, 0, 0, 0, name.len() + 1, 0] {
            out.extend_from_slice(format!("{v:08X}").as_bytes());
        }
        out.extend_from_slice(name.as_bytes());
        out.push(0);
        out.resize(pad(out.len(), 4), 0);
        out.extend_from_slice(data);
        out.resize(pad(out.len(), 4), 0);
    }
    out.extend_from_slice(&cpio[at..]);
    Ok(out)
}

pub fn patch(img: &[u8], init: &[u8]) -> Result<Vec<u8>> {
    patch_as(img, init, None)
}

/// `build`: the ROM's build ID, written down if its ramdisk has no build.prop.
pub fn patch_as(img: &[u8], init: &[u8], build: Option<&str>) -> Result<Vec<u8>> {
    boot_version(img)?;
    ensure!(build.is_none_or(|b| !b.is_empty() && b.bytes().all(|c| c.is_ascii_alphanumeric() || b".-_".contains(&c))), "bad build ID");
    ensure!(init.len() >= 20 && init.starts_with(b"\x7fELF") && init[18..20] == [183, 0], "new init is not an ARM64 ELF");
    let (ksize, rsize) = (u32le(img, 8)?, u32le(img, 12)?);
    let start = PAGE + pad(ksize, PAGE);
    let old = cut(img, start, rsize);
    ensure!(old.len() == rsize && (old.starts_with(LZ4) || old.starts_with(GZIP)), "ramdisk is truncated, or not lz4 legacy or gzip");
    let (cpio, inits) = rewrite(&unpack(old)?, "init", |_| init.to_vec())?;
    ensure!(inits == 1, "expected one /init, found {inits}");
    let (mut cpio, props) = rewrite(&cpio, PROP_FILE, with_prop)?;
    if props == 0 {
        // pipa's ROMs and AOSPA have no such file. First-stage init hands it to the second stage if it is there.
        cpio = add_prop_file(&cpio, build)?;
    }
    let new = pack_like(old, &cpio)?;
    let mut out = img[..start].to_vec();
    out[12..16].copy_from_slice(&(new.len() as u32).to_le_bytes());
    out[1580..1584].fill(0);
    out.extend_from_slice(&new);
    out.resize(out.len() + pad(new.len(), PAGE) - new.len(), 0);
    ensure!(out.len() <= img.len(), "new image is larger than the original");
    out.resize(img.len(), 0);
    Ok(out)
}

/// Is this text in the boot ramdisk?
pub fn inits_have(img: &[u8], mark: &[u8]) -> Result<bool> {
    boot_version(img)?;
    let (ksize, rsize) = (u32le(img, 8)?, u32le(img, 12)?);
    Ok(has(&unpack(cut(img, 4096 + pad(ksize, 4096), rsize))?, mark))
}

/// Does boot.img carry the patched init and the GSI property?
pub fn patched(img: &[u8]) -> Result<bool> {
    if boot_version(img).is_err() {
        return Ok(false);
    }
    let (ksize, rsize) = (u32le(img, 8)?, u32le(img, 12)?);
    let cpio = unpack(cut(img, 4096 + pad(ksize, 4096), rsize))?;
    Ok(has(&cpio, INIT_MARK) && has_prop(&cpio)?)
}

#[cfg(test)]
#[path = "ramdisk_tests.rs"]
mod tests;
