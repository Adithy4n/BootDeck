//! prepare-dtb and collect-dt: device-tree helpers for a PC or Termux.
use crate::images::{cut, pad, sum32, u32le};
use crate::rom_dtb::{read, write};
use crate::text::be;
use crate::trim::{dtb_list, overlay_list, root_key};
use anyhow::{Context, Result, bail, ensure};
use regex::bytes::{Captures, Regex};
use std::{env, fs, io::Write, path::Path, process::Command};

fn words(v: &[u8]) -> String {
    v.as_chunks::<4>().0.iter().map(|c| format!("0x{:x}", u32::from_be_bytes(*c)))
        .collect::<Vec<_>>().join(" ")
}

fn show(kind: &str, trees: &[&[u8]]) {
    for (i, d) in trees.iter().enumerate() {
        match root_key(d) {
            Ok((msm, board, model)) => {
                let model = model.unwrap_or_default();
                println!("{kind} {i:2}  msm-id {}  board-id {}  {}", words(&msm), words(&board),
                    String::from_utf8_lossy(&model).trim_end_matches('\0'));
            }
            Err(_) => println!("{kind} {i:2}  no IDs"),
        }
    }
}

/// Compile merge_dt from the repo's sources into `folder`.
fn build_merge_dt(repo: &Path, folder: &Path, device: &str) -> Result<std::path::PathBuf> {
    let lib = repo.join("third_party/libfdt");
    let exe = folder.join("merge_dt");
    let mut sources = vec![repo.join("tools/merge_dt.c"), repo.join("loader/prepare.c"), repo.join("loader/merge.c")];
    sources.extend(["fdt", "fdt_ro", "fdt_rw", "fdt_wip", "fdt_sw", "fdt_overlay", "fdt_strerror"]
        .map(|n| lib.join(format!("{n}.c"))));
    let status = Command::new(env::var("CC").unwrap_or_else(|_| "cc".into()))
        .args(["-O2", "-w"]).arg("-I").arg(&lib).arg("-I").arg(repo.join("loader")).arg("-I").arg(repo.join("devices").join(device))
        .args(&sources).arg("-o").arg(&exe).status().context("cannot run the C compiler")?;
    ensure!(status.success(), "compiling merge_dt failed");
    Ok(exe)
}

pub fn prepare(args: &[&str]) -> Result<()> {
    const USAGE: &str = "usage: prepare-dtb VENDOR_BOOT DTBO --list | --dtb N --dtbo M [-o rom.dtb]\n\
        Runs from the repo (or set SKY_REPO); needs a C compiler.";
    let (mut files, mut list, mut n, mut m, mut out) = (Vec::new(), false, None, None, "rom.dtb");
    let mut it = args.iter().copied();
    while let Some(a) = it.next() {
        match a {
            "--list" => list = true,
            "--dtb" => n = Some(it.next().context(USAGE)?.parse::<usize>()?),
            "--dtbo" => m = Some(it.next().context(USAGE)?.parse::<usize>()?),
            "-o" => out = it.next().context(USAGE)?,
            _ => files.push(a),
        }
    }
    let [vendor, dtbo] = files[..] else { bail!(USAGE) };
    let (vendor, dtbo) = (read(vendor)?, read(dtbo)?);
    let dtbs = dtb_list(&vendor)?.dtbs;
    let overs: Vec<&[u8]> = overlay_list(&dtbo)?.into_iter().map(|x| x.1).collect();
    if list {
        show("DTB    ", &dtbs);
        show("overlay", &overs);
        return Ok(());
    }
    let (Some(n), Some(m)) = (n, m) else { bail!("give --dtb and --dtbo (see --list)") };
    ensure!(n < dtbs.len() && m < overs.len(), "no such entry");
    let repo = env::var("SKY_REPO").unwrap_or_else(|_| ".".into());
    ensure!(Path::new(&repo).join("tools/merge_dt.c").is_file(), "run this from the repo, or set SKY_REPO");
    let temp = env::temp_dir().join(format!("skytool-dtb-{}", std::process::id()));
    fs::create_dir(&temp)?;
    let merge = || -> Result<()> {
        let mut names = Vec::new();
        for (name, d) in [("base.dtb", dtbs[n]), ("over.dtbo", overs[m])] {
            ensure!(d.len() >= 40 && be(d, 0)? == 0xd00dfeed && be(d, 4)? == d.len(),
                "{name}: not a whole device tree");
            let path = temp.join(name);
            write(&path, d)?;
            names.push(path);
        }
        // the tree it makes here is the same for every phone; only merge_dt --check differs
        let exe = build_merge_dt(Path::new(&repo), &temp, "sky")?;
        ensure!(Command::new(exe).args(&names).arg(out).status()?.success(), "merge_dt failed");
        Ok(())
    };
    let result = merge();
    let _ = fs::remove_dir_all(&temp);
    result?;
    let d = read(out)?;
    println!("{out} {}", d.len());
    let base = Path::new(out).file_name().context("bad output name")?.to_string_lossy();
    println!("boot.cfg lines for this entry:\n  dtb {}/{base}\n  sum_dtb {:08X}", crate::rom::dir(), sum32(&d));
    Ok(())
}

/// (name, value offset, length) for every property of a device tree.
fn props(d: &[u8]) -> Result<Vec<(String, usize, usize)>> {
    ensure!(be(d, 0)? == 0xd00dfeed, "not a device tree");
    let zero = |from: usize| -> Result<usize> {
        let tail = d.get(from..).context("damaged tree")?;
        Ok(from + tail.iter().position(|&b| b == 0).context("damaged tree")?)
    };
    let (mut p, strings, mut out) = (be(d, 8)?, be(d, 12)?, Vec::new());
    loop {
        let tag = be(d, p)?;
        p += 4;
        match tag {
            1 => p = (zero(p)? + 4) & !3,
            3 => {
                let (n, s) = (be(d, p)?, strings + be(d, p + 4)?);
                p += 8;
                ensure!(p + n <= d.len(), "damaged tree");
                out.push((String::from_utf8(d[s..zero(s)?].to_vec())?, p, n));
                p = (p + n + 3) & !3;
            }
            9 => return Ok(out),
            _ => {}
        }
    }
}

fn replace_all(data: &mut [u8], from: &[u8], to: &[u8]) {
    let mut i = 0;
    while i + from.len() <= data.len() {
        if data[i..].starts_with(from) {
            data[i..i + from.len()].copy_from_slice(to);
            i += from.len();
        } else {
            i += 1;
        }
    }
}

/// A copy of a tree with identifiers blanked. The size does not change.
fn scrub(tree: &[u8]) -> Result<Vec<u8>> {
    let secret = regex::Regex::new(
        r"(?i)serial|mac-address|bd-address|bdaddr|seed|imei|meid|cpuid|unique-?id|(^|,)uid$")?;
    let arg = Regex::new(r"(?i-u)((?:serialno|cpuid|imei\w*|meid\w*|\w*mac\w*addr\w*|wifimac|btmac)=)([^ \x00\n]+)")?;
    let mac = Regex::new(r"(?-u)(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")?;
    let mut d = tree.to_vec();
    let mut found: Vec<Vec<u8>> = Vec::new();
    for (name, at, n) in props(tree)? {
        let value = d[at..at + n].to_vec();
        if secret.is_match(&name) {
            if name == "serial-number" {
                let end = value.iter().rposition(|&b| b != 0).map_or(0, |i| i + 1);
                found.push(value[..end].to_vec());
            }
            d[at..at + n].fill(0);
        }
        found.extend(arg.captures_iter(&value).map(|c| c[2].to_vec()));
    }
    let d = arg.replace_all(&d, |c: &Captures| [&c[1], &b"X".repeat(c[2].len())].concat());
    let mut out = mac.replace_all(&d, &b"XX:XX:XX:XX:XX:XX"[..]).into_owned();
    for v in found.iter().filter(|v| v.len() >= 6) {
        // the same value may sit elsewhere, as text or as a number
        replace_all(&mut out, v, &b"X".repeat(v.len()));
        if v.len() == 8 && v.iter().all(u8::is_ascii_hexdigit) {
            let number = u32::from_str_radix(std::str::from_utf8(v)?, 16)?;
            replace_all(&mut out, &number.to_be_bytes(), &[0; 4]);
        }
    }
    ensure!(out.len() == tree.len(), "scrubbing changed the size");
    Ok(out)
}

fn base_dtb(v: &[u8], mut want: usize) -> Result<&[u8]> {
    ensure!(v.starts_with(b"VNDRBOOT"), "not a vendor_boot");
    let page = u32le(v, 12)?;
    ensure!(page > 0, "bad page size");
    let mut p = pad(u32le(v, 2096)?, page) + pad(u32le(v, 24)?, page);
    if be(v, p + 4)? == u32le(v, 2100)? {
        want = 0; // trimmed: the wanted DTB is the only one
    }
    for _ in 0..want {
        let size = be(v, p + 4)?;
        ensure!(size > 0, "bad DTB size");
        p += size;
    }
    ensure!(be(v, p)? == 0xd00dfeed, "no such DTB");
    Ok(cut(v, p, be(v, p + 4)?))
}

fn overlay(t: &[u8], mut want: usize) -> Result<&[u8]> {
    if be(t, 16)? == 1 {
        want = 0;
    }
    ensure!(be(t, 0)? == 0xd7b7ab1e && be(t, 16)? > want, "no such overlay");
    let e = be(t, 20)? + want * be(t, 12)?;
    Ok(cut(t, be(t, e + 4)?, be(t, e)?))
}

pub fn collect(args: &[&str]) -> Result<()> {
    let out = args.first().copied().unwrap_or("sky-dt.zip");
    let index = |i: usize, default: usize| args.get(i).map_or(Ok(default), |s| s.parse::<usize>());
    let (vendor, dtbo) = (read("vendor_boot.img")?, read("dtbo.img")?);
    let parts = [
        ("abl.dtb", scrub(&read("abl.dtb")?)?),
        ("base.dtb", base_dtb(&vendor, index(1, 8)?)?.to_vec()),
        ("overlay.dtbo", overlay(&dtbo, index(2, 27)?)?.to_vec()),
    ];
    let mut z = zip::ZipWriter::new(fs::File::create(out)?);
    let options = zip::write::SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);
    for (name, data) in parts {
        z.start_file(name, options)?;
        z.write_all(&data)?;
        println!("{name} {}", data.len());
    }
    z.finish()?;
    println!("written {out}");
    Ok(())
}
