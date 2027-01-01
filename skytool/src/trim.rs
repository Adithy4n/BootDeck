//! trim-dt
use crate::images::{boot_version, cut, pad, u32le, vendor_layout};
use crate::text::be;
use anyhow::{Context, Result, bail, ensure};
use std::{fs, path::Path};

const P: usize = 4096;
const MAGIC: usize = 0xd00dfeed;

fn cstr(d: &[u8], at: usize) -> Result<&[u8]> {
    let s = d.get(at..).context("string outside the tree")?;
    Ok(&s[..s.iter().position(|&b| b == 0).context("unterminated string")?])
}

/// msm-id, board-id and model of a tree's root node. pipa's overlays have no msm-id: it is empty then.
pub(crate) fn root_key(d: &[u8]) -> Result<(Vec<u8>, Vec<u8>, Option<Vec<u8>>)> {
    let (mut p, strings, mut depth) = (be(d, 8)?, be(d, 12)?, 0i64);
    let (mut msm, mut board, mut model) = (None, None, None);
    loop {
        let tag = be(d, p)?;
        p += 4;
        match tag {
            1 => {
                depth += 1;
                p = (p + cstr(d, p)?.len() + 4) & !3;
            }
            2 => depth -= 1,
            3 => {
                let (n, s) = (be(d, p)?, strings + be(d, p + 4)?);
                let name = cstr(d, s)?;
                if depth == 1 {
                    let value = cut(d, p + 8, n).to_vec();
                    match name {
                        b"qcom,msm-id" => msm = Some(value),
                        b"qcom,board-id" => board = Some(value),
                        b"model" => model = Some(value),
                        _ => {}
                    }
                }
                p = (p + 8 + n + 3) & !3;
            }
            4 => {}
            _ => break,
        }
    }
    match (msm, board) {
        (m, Some(b)) => Ok((m.unwrap_or_default(), b, model)),
        _ => bail!("tree has no board-id"),
    }
}

/// /chosen bootargs of a tree, or nothing.
pub(crate) fn chosen_bootargs(d: &[u8]) -> Result<Vec<u8>> {
    let (mut p, strings) = (be(d, 8)?, be(d, 12)?);
    let mut stack: Vec<&[u8]> = Vec::new();
    loop {
        let tag = be(d, p)?;
        p += 4;
        match tag {
            1 => {
                let name = cstr(d, p)?;
                stack.push(name);
                p = (p + name.len() + 4) & !3;
            }
            2 => {
                stack.pop().context("damaged tree")?;
            }
            3 => {
                let (n, s) = (be(d, p)?, strings + be(d, p + 4)?);
                if stack.len() == 2 && stack[0].is_empty() && stack[1] == b"chosen" && cstr(d, s)? == b"bootargs" {
                    return Ok(cut(d, p + 8, n).to_vec());
                }
                p = (p + 8 + n + 3) & !3;
            }
            4 => {}
            _ => return Ok(Vec::new()),
        }
    }
}

fn find(trees: &[&[u8]], want: &[u8], what: &str) -> Result<usize> {
    let key = root_key(want)?;
    let hits: Vec<usize> = (0..trees.len()).filter(|&i| root_key(trees[i]).is_ok_and(|k| k == key)).collect();
    let mut distinct: Vec<&[u8]> = hits.iter().map(|&i| trees[i]).collect();
    distinct.sort_unstable();
    distinct.dedup();
    ensure!(distinct.len() == 1, "{what}: {} different entries match the reference", distinct.len());
    Ok(hits[0])
}

pub(crate) struct Vendor<'a> {
    hsize: usize,
    pub(crate) tsize: usize,
    pub(crate) bsize: usize,
    at: usize,
    pub(crate) rest: usize,
    pub(crate) dtbs: Vec<&'a [u8]>,
}

pub(crate) fn dtb_list(v: &[u8]) -> Result<Vendor<'_>> {
    let l = vendor_layout(v)?;
    let (hsize, at, dsize, rest, tsize, bsize) = (l.hsize, l.dtb, l.dsize, l.table, l.tsize, l.bsize);
    let (mut dtbs, mut p) = (Vec::new(), at);
    while p < at + dsize {
        ensure!(p + 8 <= at + dsize && be(v, p)? == MAGIC, "bad DTB list");
        let n = be(v, p + 4)?;
        ensure!(n >= 40 && n <= at + dsize - p, "bad DTB size");
        dtbs.push(&v[p..p + n]);
        p += n;
    }
    Ok(Vendor { hsize, tsize, bsize, at, rest, dtbs })
}

fn padded(out: &mut Vec<u8>, d: &[u8], size: usize) {
    out.extend_from_slice(d);
    out.resize(out.len() + pad(size, P).saturating_sub(d.len()), 0);
}

pub(crate) fn trim_vendor_boot(v: &[u8], want: usize) -> Result<Vec<u8>> {
    let l = dtb_list(v)?;
    let d = *l.dtbs.get(want).with_context(|| format!("there is no DTB {want} (found {})", l.dtbs.len()))?;
    ensure!(d.len() >= 40 && be(d, 4)? == d.len(), "DTB {want}: not a whole device tree");
    let mut out = cut(v, 0, pad(l.hsize, P)).to_vec();
    out[2100..2104].copy_from_slice(&(d.len() as u32).to_le_bytes());
    out.extend_from_slice(cut(v, pad(l.hsize, P), l.at.saturating_sub(pad(l.hsize, P))));
    padded(&mut out, d, d.len());
    let mut rest = l.rest;
    for size in [l.tsize, l.bsize] {
        padded(&mut out, cut(v, rest, size), size);
        rest += pad(size, P);
    }
    Ok(out)
}

/// (table entry offset, tree) for every overlay.
pub(crate) fn overlay_list(t: &[u8]) -> Result<Vec<(usize, &[u8])>> {
    ensure!(t.len() >= 32 && be(t, 0)? == 0xd7b7ab1e, "not a dtbo image");
    let (hsize, esize, count, table) = (be(t, 8)?, be(t, 12)?, be(t, 16)?, be(t, 20)?);
    ensure!(hsize == 32 && esize == 32, "unknown dtbo table layout");
    ensure!(count > 0 && count <= 1024 && table + count * esize <= t.len(), "bad dtbo table");
    (0..count).map(|i| {
        let e = table + i * esize;
        let (size, off) = (be(t, e)?, be(t, e + 4)?);
        ensure!(off + size <= t.len(), "dtbo is truncated");
        Ok((e, &t[off..off + size]))
    }).collect()
}

pub(crate) fn trim_dtbo(t: &[u8], want: usize) -> Result<Vec<u8>> {
    let found = overlay_list(t)?;
    let &(e, d) = found.get(want).with_context(|| format!("there is no overlay {want} (found {})", found.len()))?;
    ensure!(d.len() >= 40 && be(d, 0)? == MAGIC && be(d, 4)? == d.len(),
        "overlay {want} (compressed overlays are not handled): not a whole device tree");
    let mut out = t[..32].to_vec();
    out[4..8].copy_from_slice(&(64 + d.len() as u32).to_be_bytes());
    out[16..20].copy_from_slice(&1u32.to_be_bytes());
    out[20..24].copy_from_slice(&32u32.to_be_bytes());
    let mut entry = t.get(e..e + 32).context("bad dtbo table")?.to_vec(); // id, rev and custom fields stay
    entry[4..8].copy_from_slice(&64u32.to_be_bytes());
    out.extend_from_slice(&entry);
    out.extend_from_slice(d);
    out.resize(pad(out.len(), P), 0);
    Ok(out)
}

pub(crate) fn trim_boot(b: &[u8]) -> Result<Vec<u8>> {
    boot_version(b)?;
    let (k, r) = (u32le(b, 8)?, u32le(b, 12)?);
    let end = P + pad(k, P) + pad(r, P);
    ensure!(P + pad(k, P) + r <= b.len(), "boot.img is truncated");
    let mut out = b[..P].to_vec();
    out[1580..1584].fill(0);
    out.extend_from_slice(cut(b, P, end - P));
    out.resize(end, 0);
    Ok(out)
}

pub fn run(args: &[&str]) -> Result<()> {
    const USAGE: &str = "usage: trim-dt --boot BOOT | VENDOR_BOOT DTBO --dtb N --dtbo M [-o DIR] [--ref VENDOR_BOOT DTBO]";
    if let ["--boot", file] = args {
        // in place, a staged copy for cust only
        let out = trim_boot(&fs::read(file)?)?;
        fs::write(file, &out)?;
        println!("boot.img: trimmed to {} bytes", out.len());
        return Ok(());
    }
    let (mut files, mut n, mut m, mut folder, mut reference) = (Vec::new(), None, None, ".", None);
    let mut it = args.iter().copied();
    while let Some(a) = it.next() {
        match a {
            "--dtb" => n = Some(it.next().context(USAGE)?.parse::<usize>()?),
            "--dtbo" => m = Some(it.next().context(USAGE)?.parse::<usize>()?),
            "-o" => folder = it.next().context(USAGE)?,
            "--ref" => reference = Some((it.next().context(USAGE)?, it.next().context(USAGE)?)),
            _ => files.push(a),
        }
    }
    let ([vendor, dtbo], Some(mut n), Some(mut m)) = (files.as_slice(), n, m) else { bail!(USAGE) };
    // both are checked before either file is written
    let (v, t) = (fs::read(vendor)?, fs::read(dtbo)?);
    if let Some((rv, rt)) = reference {
        let (rv, rt) = (fs::read(rv)?, fs::read(rt)?);
        let (a, b) = (dtb_list(&rv)?.dtbs, overlay_list(&rt)?);
        ensure!(n < a.len() && m < b.len(), "no such entry in the reference");
        n = find(&dtb_list(&v)?.dtbs, a[n], "DTB")?;
        let trees: Vec<&[u8]> = overlay_list(&t)?.into_iter().map(|x| x.1).collect();
        m = find(&trees, b[m].1, "overlay")?;
    }
    let outs = [("vendor_boot_trim.img", trim_vendor_boot(&v, n)?), ("dtbo_trim.img", trim_dtbo(&t, m)?)];
    println!("taking DTB {n} and overlay {m}");
    for (name, data) in outs {
        fs::write(Path::new(folder).join(name), &data)?;
        println!("{name} {}", data.len());
    }
    Ok(())
}
