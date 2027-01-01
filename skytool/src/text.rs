//! sum1mb, rom-info, vbinfo, sky-fstab, rom-fstab
use crate::images::{cut, pad, u32le, vendor_layout};
use anyhow::{Context, Result, bail, ensure};
use std::{collections::{BTreeMap, BTreeSet}, fs, io::Read};

pub(crate) const SPARSE: &[u8] = b"\x3a\xff\x26\xed";

pub(crate) fn be(d: &[u8], o: usize) -> Result<usize> {
    let b = d.get(o..o + 4).context("image is too short")?;
    Ok(u32::from_be_bytes(b.try_into()?) as usize)
}

pub fn sum1mb(file: &str) -> Result<u32> {
    let mut d = vec![0; 1 << 20];
    fs::File::open(file)?.read_exact(&mut d).context("file is shorter than 1 MiB")?;
    Ok(d.as_chunks::<4>().0.iter().fold(0u32, |s, c| s.wrapping_add(u32::from_le_bytes(*c))))
}

pub fn rom_info(d: &[u8]) -> Result<String> {
    ensure!(d.starts_with(b"ANDROID!") && u32le(d, 40)? >= 3, "not a v3/v4 boot image");
    let v = u32le(d, 16)?;
    let (major, patch) = (v >> 25, v & 0x7ff);
    ensure!(major != 0 && patch != 0, "version not set in header; read it from the ROM's build.prop");
    Ok(format!("android={major}\npatch={}-{:02}\ninit=prebuilt/init/android-{major}/init", 2000 + (patch >> 4), patch & 15))
}

fn hex(n: usize) -> String {
    format!("{n:#x}")
}

pub fn vbinfo(d: &[u8]) -> Result<Vec<String>> {
    if !d.starts_with(b"VNDRBOOT") {
        return Ok(vec!["not a vendor_boot image".into()]);
    }
    let (ver, page, rd) = (u32le(d, 8)?, u32le(d, 12)?, u32le(d, 24)?);
    let (hsize, dsize) = (u32le(d, 2096)?, u32le(d, 2100)?);
    let mut out = vec![format!("version {ver} page {page} header {hsize} ramdisk {} dtb {}", hex(rd), hex(dsize))];
    if page == 0 {
        return Ok(out);
    }
    let at = pad(hsize, page) + pad(rd, page);
    let first: String = cut(d, at, 16).iter().map(|b| format!("{b:02x}")).collect();
    out.push(format!("dtb section at {}, first bytes {first}", hex(at)));
    let (mut off, mut n) = (at, 0);
    while off + 8 <= (at + dsize).min(d.len()) {
        let (magic, size) = (be(d, off)?, be(d, off + 4)?);
        if magic != 0xd00dfeed || size < 40 || off + size > at + dsize {
            out.push(format!("stopped at {}: word {magic:#010x} size {}", hex(off), hex(size)));
            break;
        }
        off += size;
        n += 1;
    }
    out.push(format!("device trees: {n}"));
    out.push(match d.windows(4).position(|w| w == b"\xd0\x0d\xfe\xed") {
        Some(i) => format!("first device tree magic in file: {}", hex(i)),
        None => "no device tree magic in file".into(),
    });
    Ok(out)
}

/// Universal newlines and line splitting, for the ASCII files these tools read.
fn lines(text: &str) -> Vec<String> {
    let t = text.replace("\r\n", "\n").replace('\r', "\n");
    let mut v: Vec<String> = t.split('\n').map(str::to_owned).collect();
    if v.last().is_some_and(String::is_empty) {
        v.pop();
    }
    v
}

pub fn sky_fstab(text: &str) -> Result<String> {
    let (mut out, mut seen) = (Vec::new(), BTreeSet::new());
    for line in lines(text) {
        let mut f: Vec<String> = line.split_whitespace().map(str::to_owned).collect();
        if f.len() < 5 || f[0].starts_with('#') {
            out.push(line);
            continue;
        }
        // /dev/block/(?:\S*/)?by-name/(userdata|metadata|misc)
        let found = f[0].strip_prefix("/dev/block/").and_then(|rest| {
            ["userdata", "metadata", "misc"].into_iter().find(|n| {
                rest.strip_suffix(n)
                    .and_then(|r| r.strip_suffix("by-name/"))
                    .is_some_and(|r| r.is_empty() || r.ends_with('/'))
            })
        });
        if let Some(n) = found {
            f[0] = format!("/dev/block/mapper/{}", if n == "userdata" { "userdata_sky" } else { n });
            seen.insert(n);
        }
        let keep = found.is_some_and(|n| n != "misc");
        let flags: Vec<&str> = f[4].split(',')
            .filter(|x| !matches!(x.split('=').next(), Some("avb" | "avb_keys")) && (keep || *x != "formattable"))
            .collect();
        let joined = flags.join(",");
        f[4] = if joined.is_empty() { "defaults".into() } else { joined };
        out.push(f.join(" "));
    }
    let missing: Vec<&str> = ["metadata", "misc", "userdata"].into_iter().filter(|n| !seen.contains(n)).collect();
    ensure!(missing.is_empty(), "fstab has no by-name entry for: {}", missing.join(", "));
    Ok(out.join("\n") + "\n")
}

/// The ramdisk fragments of a vendor_boot (as kernel-flash reads them); v3 has one.
fn fragments(img: &[u8]) -> Result<Vec<&[u8]>> {
    let l = vendor_layout(img)?;
    let (at, vsize, table, tsize, bc, bsize) = (l.ramdisk, l.rsize, l.table, l.tsize, l.bootconfig, l.bsize);
    if l.version == 3 {
        return Ok(vec![cut(img, at, vsize)]);
    }
    let (count, esize) = (u32le(img, 2116)?, u32le(img, 2120)?);
    ensure!(count != 0 && esize >= 108 && Some(tsize) == count.checked_mul(esize) && bc + bsize <= img.len(),
        "vendor_boot is truncated or has a bad ramdisk table");
    (0..count).map(|i| {
        let e = table + i * esize;
        let (size, offset) = (u32le(img, e)?, u32le(img, e + 4)?);
        ensure!(offset + size <= vsize, "vendor_boot ramdisk table points outside");
        Ok(cut(img, at + offset, size))
    }).collect()
}

pub fn rom_fstab(img: &[u8]) -> Result<Vec<String>> {
    let mut found: BTreeMap<String, (String, bool)> = BTreeMap::new();
    let mut shared = BTreeSet::new();
    for frag in fragments(img)? {
        let cpio = crate::ramdisk::unpack(frag)?;
        let mut pos = 0;
        while pos < cpio.len() {
            if cpio[pos] == 0 {
                pos += 1;
                continue;
            }
            let head = cut(&cpio, pos, 110);
            ensure!(head.len() == 110 && head.starts_with(b"070701"), "damaged cpio");
            let field = |i: usize| -> Result<usize> {
                Ok(usize::from_str_radix(std::str::from_utf8(&head[6 + 8 * i..14 + 8 * i])?, 16)?)
            };
            let (mode, size, namelen) = (field(1)?, field(6)?, field(11)?);
            let data = pos + pad(110 + namelen, 4);
            let name = cut(&cpio, pos + 110, namelen.saturating_sub(1));
            if name.rsplit(|&b| b == b'/').next().is_some_and(|n| n.starts_with(b"fstab")) && mode & 0o170000 == 0o100000 {
                let text: String = cut(&cpio, data, size).iter().map(|&b| b as char).collect();
                for line in lines(&text) {
                    let f: Vec<&str> = line.split_whitespace().collect();
                    if f.len() < 5 || f[0].starts_with('#') {
                        continue;
                    }
                    if f[1] == "/data" || f[1] == "/metadata" {
                        // first entry wins, as in fs_mgr
                        found.entry(f[1][1..].into())
                            .or_insert((f[2].into(), f[4].split(',').any(|x| x == "formattable")));
                    } else if f[0].contains("/by-name/") && f[1] != "/misc" {
                        shared.insert(f[1].to_owned());
                    }
                }
            }
            pos = data + pad(size, 4);
        }
    }
    let mut out = Vec::new();
    for n in ["data", "metadata"] {
        let Some((kind, yes)) = found.get(n) else { bail!("the fstab has no /data and /metadata entry") };
        out.push(format!("{n} {kind} {}", if *yes { "yes" } else { "no" }));
    }
    out.extend(shared.into_iter().map(|m| format!("shared {m}")));
    Ok(out)
}
