//! rom-dtb: the test ROM's own device tree, from its vendor_boot and dtbo. Writes no partition.
use crate::images::{LZ4, cut, key_of, pad, strip, sum32, u32le};
use crate::text::be;
use crate::trim::{self, dtb_list, overlay_list, root_key};
use anyhow::{Context, Result, bail, ensure};
use regex::{NoExpand, Regex, bytes};
use std::{collections::HashSet, fs, io::Write, path::Path, process::Command};

const IMAGES: [(&str, &[u8]); 3] =
    [("boot.img", b"ANDROID!"), ("vendor_boot.img", b"VNDRBOOT"), ("dtbo.img", b"\xd7\xb7\xab\x1e")];
const TREE_KEYS: [&str; 5] = ["dtb", "sum_dtb", "drop", "sum_drop", "kernel"];
const DT_MAX: usize = 0x200000; // DT_MAX in loader/stub.c
const DROP_MAX: usize = 0x8000; // DROP_MAX in loader/stub.c
const MARK: &str = "# tree picked by hand:";
const FDT: &str = "/sys/firmware/fdt";

pub type Hand = Option<(usize, usize)>;

pub fn write(path: impl AsRef<Path>, data: &[u8]) -> Result<()> {
    let path = path.as_ref();
    let mut f = fs::File::create(path).with_context(|| path.display().to_string())?;
    f.write_all(data)?;
    f.sync_all()?;
    Ok(())
}

pub fn read(path: impl AsRef<Path>) -> Result<Vec<u8>> {
    let path = path.as_ref();
    fs::read(path).with_context(|| path.display().to_string())
}

#[derive(Default)]
struct Conf {
    hand: Hand,
    /// menu, timeout, default: the lines for boot.cfg
    keep: String,
}

fn conf(text: &str) -> Result<Conf> {
    let mut seen: Vec<(&str, String)> = Vec::new();
    for line in text.lines() {
        let f: Vec<&str> = line.split('#').next().unwrap_or("").split_whitespace().collect();
        if f.is_empty() {
            continue;
        }
        ensure!(f.len() == 2, "rom.conf: want 'name value': {}", line.trim());
        let (k, v) = (f[0], f[1]);
        ensure!(!seen.iter().any(|s| s.0 == k), "rom.conf: {k} is given twice");
        let v = match k {
            "menu" => {
                ensure!(matches!(v, "ask" | "direct"), "rom.conf: menu must be ask or direct");
                v.to_string()
            }
            "default" => {
                ensure!(matches!(v, "main" | "rom"), "rom.conf: default must be main or rom");
                v.to_string()
            }
            "dtb" | "dtbo" | "timeout" => {
                ensure!(v.len() <= 3 && v.bytes().all(|b| b.is_ascii_digit()), "rom.conf: {k} must be a number");
                v.parse::<usize>()?.to_string()
            }
            _ => bail!("rom.conf: unknown setting {k}"),
        };
        seen.push((k, v));
    }
    let get = |k: &str| seen.iter().find(|s| s.0 == k).map(|s| s.1.as_str());
    let hand = match (get("dtb"), get("dtbo")) {
        (Some(a), Some(b)) => Some((a.parse()?, b.parse()?)),
        (None, None) => None,
        _ => bail!("rom.conf: give both dtb and dtbo, or neither"),
    };
    let keep = ["menu", "timeout", "default"].iter().filter_map(|k| get(k).map(|v| format!("{k} {v}\n"))).collect();
    Ok(Conf { hand, keep })
}

/// What ABL passed on: /proc/bootconfig (sky), or one command line word a line (pipa has no bootconfig).
pub fn boot_args(given: Option<&str>) -> Result<String> {
    let mut all = match (given, fs::read("/proc/bootconfig")) {
        (Some(path), _) => read(path)?,
        (None, Ok(data)) => data,
        (None, Err(e)) if e.kind() == std::io::ErrorKind::NotFound => Vec::new(),
        (None, Err(e)) => return Err(e).context("/proc/bootconfig"),
    };
    if given.is_none() {
        all.push(b'\n');
        all.extend(read("/proc/cmdline")?.iter().map(|&b| if b == b' ' { b'\n' } else { b }));
    }
    Ok(all.iter().filter(|&&b| b != 0).map(|&b| b as char).collect())
}

fn bootconfig_index(text: &str, name: &str) -> Result<Option<usize>> {
    let re = Regex::new(&format!(r#"(?m)^\s*androidboot\.{name}\s*=\s*"?([0-9]+)"?"#))?;
    Ok(re.captures(text).map(|c| c[1].parse().unwrap_or(usize::MAX)))
}

/// The (chip id, revision) pairs of a qcom,msm-id.
fn chips(msm: &[u8]) -> HashSet<&[u8]> {
    msm.as_chunks::<8>().0.iter().map(|c| &c[..]).collect()
}

/// The index in trees of the entry for the same board as reference.
fn matching(trees: &[&[u8]], reference: &[u8], what: &str, chip: Option<&[u8]>) -> Result<usize> {
    let want = root_key(reference)?;
    let mine = chips(chip.filter(|c| !c.is_empty()).unwrap_or(&want.0));
    let keys: Vec<_> = trees.iter().map(|d| root_key(d).ok()).collect();
    for pass in 0..3 {
        let hits: Vec<usize> = (0..keys.len())
            .filter(|&i| {
                keys[i].as_ref().is_some_and(|k| match pass {
                    0 => *k == want,
                    1 => k.0 == want.0 && k.1 == want.1,
                    _ => k.1 == want.1 && !chips(&k.0).is_disjoint(&mine),
                })
            })
            .collect();
        if !hits.is_empty() {
            let distinct: HashSet<&[u8]> = hits.iter().map(|&i| trees[i]).collect();
            let list: Vec<String> = hits.iter().map(usize::to_string).collect();
            ensure!(distinct.len() == 1,
                "{what}: entries {} all fit this board; set dtb and dtbo in rom.conf", list.join(", "));
            return Ok(hits[0]);
        }
    }
    bail!("{what}: no entry has this board's msm-id and board-id; set dtb and dtbo in rom.conf")
}

fn overlays(dtbo: &[u8]) -> Result<Vec<&[u8]>> {
    Ok(overlay_list(dtbo)?.into_iter().map(|x| x.1).collect())
}

fn whole<'a>(d: &'a [u8], what: &str) -> Result<&'a [u8]> {
    ensure!(d.len() >= 40 && be(d, 0)? == 0xd00dfeed && be(d, 4)? == d.len(), "{what}: not a whole device tree");
    Ok(d)
}

/// (DTB index, overlay index, DTB, overlay) from the ROM's images. `main` is the main ROM's vendor_boot and dtbo.
pub fn pick(
    vendor_boot: &[u8],
    dtbo: &[u8],
    main: Option<(&[u8], &[u8])>,
    bootconfig: &str,
    by_hand: Hand,
) -> Result<(usize, usize, Vec<u8>, Vec<u8>)> {
    let dtbs = dtb_list(vendor_boot)?.dtbs;
    let overs = overlays(dtbo)?;
    let (n, m) = if let Some((n, m)) = by_hand {
        // an image trimmed by an earlier flash holds only the picked entry
        let n = if dtbs.len() == 1 { 0 } else { n };
        let m = if overs.len() == 1 { 0 } else { m };
        ensure!(n < dtbs.len() && m < overs.len(),
            "rom.conf: the ROM has {} DTBs and {} overlays", dtbs.len(), overs.len());
        (n, m)
    } else {
        let (ref_vendor, ref_dtbo) = main.context("the main ROM's images are needed")?;
        let ref_dtbs = dtb_list(ref_vendor)?.dtbs;
        let ref_overs = overlays(ref_dtbo)?;
        let mut found = [0; 2];
        let mut chip: Option<Vec<u8>> = None;
        for (slot, (name, trees, refs, what)) in
            [("dtb_idx", &dtbs, &ref_dtbs, "DTB"), ("dtbo_idx", &overs, &ref_overs, "overlay")].iter().enumerate()
        {
            let i = if refs.len() == 1 { Some(0) } else { bootconfig_index(bootconfig, name)? };
            let i = i.filter(|&i| i < refs.len())
                .with_context(|| format!("no usable androidboot.{name} from the bootloader; set dtb and dtbo in rom.conf"))?;
            found[slot] = matching(trees, refs[i], what, chip.as_deref())?;
            // the DTB comes first: the chip that is running
            if chip.as_ref().is_none_or(Vec::is_empty) {
                chip = Some(root_key(refs[i])?.0);
            }
        }
        (found[0], found[1])
    };
    let base = whole(dtbs[n], &format!("DTB {n}"))?.to_vec();
    let over = whole(overs[m], &format!("overlay {m} (compressed is not handled)"))?.to_vec();
    Ok((n, m, base, over))
}

/// The list the loader takes OUT of what ABL passes on. Nothing in it reaches the test ROM.
pub fn main_drop(main_boot: &[u8], main_vendor: &[u8], bootconfig: &str) -> Result<Vec<u8>> {
    ensure!(main_boot.starts_with(IMAGES[0].1), "cannot read the main ROM's boot");
    let v = dtb_list(main_vendor)?;
    let i = if v.dtbs.len() == 1 { Some(0) } else { bootconfig_index(bootconfig, "dtb_idx")? };
    let i = i.filter(|&i| i < v.dtbs.len()).context("no usable androidboot.dtb_idx from the bootloader")?;
    // a quoted space does not split
    let words = bytes::Regex::new(r#"(?-u)(?:[^ "]|"[^"]*(?:"|$))+"#)?;
    let chosen = trim::chosen_bootargs(v.dtbs[i])?;
    let mut lines: Vec<Vec<u8>> = Vec::new();
    for text in [cut(main_boot, 44, 1536), cut(main_vendor, 28, 2048), chosen.as_slice()] {
        let text = strip(text.split(|&b| b == 0).next().unwrap_or_default());
        lines.extend(words.find_iter(text).map(|w| [b"a ", w.as_bytes()].concat()));
    }
    let config = cut(main_vendor, v.rest + pad(v.tsize, 4096), v.bsize);
    let config = config.split(|&b| b == 0).next().unwrap_or_default();
    for line in config.split(|&b| b == b'\n' || b == b'\r') {
        let key = key_of(line);
        if !key.is_empty() && !key.starts_with(b"#") {
            lines.push([b"k ", key].concat());
        }
    }
    let mut seen = HashSet::new();
    let mut data = b"# the main ROM's\n".to_vec();
    for l in lines {
        if seen.insert(l.clone()) {
            data.extend(l);
            data.push(b'\n');
        }
    }
    ensure!(data.len() <= DROP_MAX, "the main ROM's list is larger than the loader takes");
    Ok(data)
}

fn merge(base: &[u8], overlay: &[u8], merge_dt: &str, out: &str, fdt: &str, names: &[String; 2]) -> Result<()> {
    write(&names[0], base)?;
    write(&names[1], overlay)?;
    let mut steps = vec![vec![names[0].as_str(), names[1].as_str(), out]];
    if std::env::var("SKY_ABL_HW").is_ok_and(|v| v == "1") {
        steps.push(vec!["--abl-hw", fdt, out]);
    }
    steps.push(vec!["--cover", fdt, out]);
    steps.push(vec!["--check", fdt, out]);
    for args in steps {
        let r = Command::new(merge_dt).args(args).output().with_context(|| merge_dt.to_string())?;
        if !r.status.success() {
            let err = String::from_utf8_lossy(&r.stderr);
            bail!("{}", if err.trim().is_empty() { "merge_dt failed" } else { err.trim() });
        }
        std::io::stdout().write_all(&r.stdout)?;
    }
    Ok(())
}

/// Merge, then refuse what the loader would refuse. Returns the tree written to out.
pub fn build(base: &[u8], overlay: &[u8], merge_dt: &str, out: &str, fdt: Option<&str>) -> Result<Vec<u8>> {
    let names = [format!("{out}.base"), format!("{out}.over")];
    let result = merge(base, overlay, merge_dt, out, fdt.unwrap_or(FDT), &names);
    for n in &names {
        let _ = fs::remove_file(n);
    }
    result?;
    let data = read(out)?;
    ensure!(data.len() <= DT_MAX, "the tree is larger than the loader takes");
    Ok(data)
}

pub fn tree_lines(data: &[u8], drop: &[u8], by_hand: Hand) -> String {
    let mark = by_hand.map(|(n, m)| format!("  {MARK} {n} {m}\n")).unwrap_or_default();
    let dir = crate::rom::dir();
    format!("{mark}  dtb {dir}/rom.dtb\n  sum_dtb {:08X}\n  drop {dir}/main.drop\n  sum_drop {:08X}\n",
        sum32(data), sum32(drop))
}

/// Only in this ROM's entry: another ROM's numbers would give a wrong tree.
pub fn by_hand_in(cfg: &str) -> Result<Hand> {
    let cfg = crate::rom::entry(cfg)?;
    let re = Regex::new(&format!(r"(?m)^\s*{} ([0-9]+) ([0-9]+)\s*$", regex::escape(MARK)))?;
    Ok(match re.captures(&cfg) {
        Some(c) => Some((c[1].parse()?, c[2].parse()?)),
        None => None,
    })
}

/// boot.cfg with this ROM's tree lines replaced by `lines` (may be empty).
pub fn set_tree(cfg: &str, lines: &str) -> Result<String> {
    let name = crate::rom::name();
    let (mut out, mut rom, mut at) = (Vec::<String>::new(), false, None);
    for line in cfg.split_inclusive('\n') {
        let f: Vec<&str> = line.split_whitespace().collect();
        if f.first() == Some(&"entry") {
            rom = f[1..] == [name.as_str()];
        } else if rom && (f.first().is_some_and(|k| TREE_KEYS.contains(k)) || line.trim().starts_with(MARK)) {
            continue;
        }
        out.push(if line.ends_with('\n') { line.to_string() } else { format!("{line}\n") });
        if rom && !f.is_empty() {
            at = Some(out.len());
        }
    }
    let at = at.with_context(|| format!("boot.cfg has no \"entry {name}\""))?;
    out.insert(at, lines.to_string());
    Ok(out.concat())
}

fn set_global(cfg: &str, key: &str, value: &str) -> Result<String> {
    let re = Regex::new(&format!(r"(?m)^{}[ \t]+\S+", regex::escape(key)))?;
    let line = format!("{key} {value}");
    Ok(if re.is_match(cfg) {
        re.replace_all(cfg, NoExpand(&line)).into_owned()
    } else {
        format!("{line}\n{cfg}")
    })
}

pub fn slot_partition(name: &str) -> Result<String> {
    let out = Command::new("getprop").arg("ro.boot.slot_suffix").output().context("getprop")?;
    ensure!(out.status.success(), "getprop failed");
    // only ever opened for reading
    Ok(format!("/dev/block/by-name/{name}{}", String::from_utf8(out.stdout)?.trim()))
}

/// Trim the copies that go to cust. Never give this the main ROM's partitions.
pub fn trimmed(vendor_boot: &[u8], dtbo: &[u8], n: usize, m: usize) -> Result<(Vec<u8>, Vec<u8>)> {
    Ok((trim::trim_vendor_boot(vendor_boot, n)?, trim::trim_dtbo(dtbo, m)?))
}

#[derive(Default)]
struct Refs<'a> {
    boot: Option<&'a str>,
    vendor: Option<&'a str>,
    dtbo: Option<&'a str>,
    bootconfig: Option<&'a str>,
    fdt: Option<&'a str>,
}

fn prepare(pre: &str, folder: &str, merge_dt: &str, refs: Refs) -> Result<()> {
    let at = |dir: &str, name: &str| Path::new(dir).join(name);
    let path = |name: &str| at(pre, name);
    let conf_path = at(folder, "rom.conf");
    let settings = if conf_path.is_file() { conf(&String::from_utf8(read(conf_path)?)?)? } else { Conf::default() };
    for (name, magic) in IMAGES {
        let own = at(folder, name);
        if own.is_file() {
            ensure!(read(&own)?.starts_with(magic), "{name} in the folder is not a {name}");
            fs::copy(&own, path(name))?;
            println!("{name}: using the one in the folder, not the OTA's");
        }
    }
    let boot = read(path("boot.img"))?;
    ensure!(boot.starts_with(IMAGES[0].1), "not a boot image");
    let kernel = cut(&boot, 4096, u32le(&boot, 8)?);
    if kernel.starts_with(b"\x1f\x8b") || kernel.starts_with(LZ4) {
        // the loader needs a raw Image
        let raw = crate::kernel::replace_kernel(&boot, &crate::kernel::raw_kernel(kernel)?)?;
        write(path("boot.img"), &raw)?;
        println!("kernel: unpacked to a raw Image");
    }
    let hand = settings.hand;
    let ref_of = |given: Option<&str>, name: &str| given.map_or_else(|| slot_partition(name), |g| Ok(g.to_string()));
    let bc = boot_args(refs.bootconfig)?;
    let main_vb = read(ref_of(refs.vendor, "vendor_boot")?)?;
    let main_dtbo = match hand {
        Some(_) => None,
        None => Some(read(ref_of(refs.dtbo, "dtbo")?)?),
    };
    let (vb, dtbo) = (read(path("vendor_boot.img"))?, read(path("dtbo.img"))?);
    let main = main_dtbo.as_deref().map(|d| (main_vb.as_slice(), d));
    let (n, m, base, over) = pick(&vb, &dtbo, main, &bc, hand)?;
    let drop = main_drop(&read(ref_of(refs.boot, "boot")?)?, &main_vb, &bc)?;
    let out = path("rom.dtb");
    let data = build(&base, &over, merge_dt, out.to_str().context("path is not UTF-8")?, refs.fdt)?;
    write(path("main.drop"), &drop)?;
    let (vb, dtbo) = trimmed(&vb, &dtbo, n, m)?;
    for (name, image) in [("vendor_boot.img", vb), ("dtbo.img", dtbo)] {
        write(path(name), &image)?;
        println!("{name}: trimmed to {} bytes", image.len());
    }
    println!("device tree: the ROM's DTB {n} and overlay {m}");
    write(path("tree.cfg"), tree_lines(&data, &drop, hand).as_bytes())?;
    write(path("global.cfg"), settings.keep.as_bytes())
}

fn apply(cfg_path: &str, pre: &str) -> Result<()> {
    let text = |p: &Path| -> Result<String> { Ok(String::from_utf8(read(p)?)?) };
    let pre = Path::new(pre);
    let mut cfg = set_tree(&text(Path::new(cfg_path))?, &text(&pre.join("tree.cfg"))?)?;
    for line in text(&pre.join("global.cfg"))?.lines() {
        let (k, v) = line.split_once(' ').context("damaged global.cfg")?;
        let name = crate::rom::name();
        // "default rom" in rom.conf means the ROM being installed
        let v = if (k, v) == ("default", "rom") { &name } else { v };
        cfg = set_global(&cfg, k, v)?;
    }
    write(cfg_path, cfg.as_bytes())
}

pub fn run(args: &[&str]) -> Result<()> {
    const USAGE: &str = "usage: rom-dtb prepare PRE FOLDER MERGE_DT | cfg BOOT_CFG PRE | conf FILE";
    let (mut refs, mut words) = (Refs::default(), Vec::new());
    let mut it = args.iter().copied();
    while let Some(a) = it.next() {
        let slot = match a {
            "--ref-boot" => &mut refs.boot,
            "--ref-vendor-boot" => &mut refs.vendor,
            "--ref-dtbo" => &mut refs.dtbo,
            "--bootconfig" => &mut refs.bootconfig,
            "--fdt" => &mut refs.fdt,
            _ => {
                words.push(a);
                continue;
            }
        };
        *slot = Some(it.next().context(USAGE)?);
    }
    match words.as_slice() {
        ["conf", file] => conf(&String::from_utf8(read(file)?)?).map(drop),
        ["cfg", cfg, pre] => apply(cfg, pre),
        ["prepare", pre, folder, merge_dt] => prepare(pre, folder, merge_dt, refs),
        _ => bail!(USAGE),
    }
}
