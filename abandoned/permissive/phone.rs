//! dm, vendor-log and permissive: debug changes to the TEST ROM only. Root.
use crate::images::{MISC_LABEL, cut, edit_cmdline, pad, u32le, vendor_layout};
use crate::rom_dtb::{read, write};
use anyhow::{Context, Result, anyhow, bail, ensure};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::io::{Read, Seek, SeekFrom, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::MetadataExt;
use std::{env, fs, path::Path, process::Command, thread, time::Duration};

// ---- device-mapper ----

const CREATE: u32 = 0xC138FD03;
const REMOVE: u32 = 0xC138FD04;
const SUSPEND: u32 = 0xC138FD06;
const LOAD: u32 = 0xC138FD09;
const HEAD: usize = 312; // struct dm_ioctl

/// struct dm_ioctl followed by its payload.
fn message(name: &str, flags: u32, payload: &[u8], count: u32) -> Result<Vec<u8>> {
    ensure!(name.len() < 128, "name is too long");
    let mut m = vec![0; HEAD];
    for (at, v) in [(0, 4), (12, (HEAD + payload.len()) as u32), (16, HEAD as u32), (20, count), (28, flags)] {
        m[at..at + 4].copy_from_slice(&v.to_le_bytes());
    }
    m[48..48 + name.len()].copy_from_slice(name.as_bytes());
    m.extend_from_slice(payload);
    Ok(m)
}

fn dm_call(number: u32, buf: &mut [u8]) -> std::io::Result<()> {
    let f = fs::OpenOptions::new().read(true).write(true).open("/dev/device-mapper")?;
    // SAFETY: the buffer holds a dm_ioctl whose data_size is the buffer's length.
    let code = unsafe { libc::ioctl(f.as_raw_fd(), number as _, buf.as_mut_ptr()) };
    if code < 0 { Err(std::io::Error::last_os_error()) } else { Ok(()) }
}

fn dm_remove(name: &str) -> Result<()> {
    match dm_call(REMOVE, &mut message(name, 0, b"", 0)?) {
        Err(e) if e.raw_os_error() != Some(libc::ENXIO) => Err(e.into()), // ENXIO: nothing to do
        _ => Ok(()),
    }
}

/// One linear target: `size` bytes of the device from `offset`.
fn table(device: u64, offset: u64, size: u64) -> Result<Vec<u8>> {
    ensure!(offset % 512 == 0 && size % 512 == 0 && size > 0, "offset and size must be whole sectors");
    let mut params = format!("{}:{} {}\0", libc::major(device), libc::minor(device), offset / 512).into_bytes();
    params.resize(pad(params.len(), 8), 0);
    let mut spec = vec![0; 40]; // struct dm_target_spec
    spec[8..16].copy_from_slice(&(size / 512).to_le_bytes());
    spec[20..24].copy_from_slice(&(40 + params.len() as u32).to_le_bytes());
    spec[24..30].copy_from_slice(b"linear");
    spec.extend(params);
    Ok(spec)
}

fn dm_create(name: &str, path: &str, offset: u64, size: u64, readonly: bool) -> Result<String> {
    let flags = u32::from(readonly);
    let device = fs::metadata(path).with_context(|| path.to_string())?.rdev();
    let mut made = message(name, flags, b"", 0)?;
    dm_call(CREATE, &mut made)?;
    let dev = u64::from_le_bytes(made[40..48].try_into()?);
    let finish = || -> Result<String> {
        dm_call(LOAD, &mut message(name, flags, &table(device, offset, size)?, 1)?)?;
        dm_call(SUSPEND, &mut message(name, 0, b"", 0)?)?; // flags 0 = resume: the table goes live
        let node = format!("/dev/block/dm-{}", (dev & 0xFF) | ((dev >> 12) & 0xFFF00));
        for _ in 0..100 {
            // ueventd makes the node
            if Path::new(&node).exists() {
                return Ok(node);
            }
            thread::sleep(Duration::from_millis(100));
        }
        bail!("{node} did not appear")
    };
    let result = finish();
    if result.is_err() {
        dm_remove(name)?;
    }
    result
}

pub fn dm(args: &[&str]) -> Result<()> {
    match args {
        ["create", name, device, offset, size, rest @ ..] if rest.is_empty() || rest == ["ro"] => {
            println!("{}", dm_create(name, device, offset.parse()?, size.parse()?, !rest.is_empty())?);
            Ok(())
        }
        ["remove", name] => dm_remove(name),
        _ => bail!("usage: dm create NAME DEVICE OFFSET SIZE [ro] | dm remove NAME"),
    }
}

// ---- common ----

const POLICY: &str = "etc/selinux/precompiled_sepolicy";
const CONTEXTS: &str = "etc/selinux/vendor_file_contexts";
const PARTS: [&str; 5] = ["odm_a", "vendor_a", "system_a", "system_ext_a", "product_a"];
const LINE: &[u8] = b"androidboot.selinux=permissive";

fn search_path() -> String {
    env::var("SKY_PATH").unwrap_or_else(|_| format!("/system/bin:{}", env::var("PATH").unwrap_or_default()))
}

fn run(cmd: &[&str]) -> Result<String> {
    let name = cmd[0].rsplit('/').next().unwrap_or(cmd[0]);
    let out = Command::new(cmd[0]).args(&cmd[1..]).env("PATH", search_path()).output()
        .with_context(|| format!("{name} failed"))?;
    if !out.status.success() {
        let text = if out.stderr.is_empty() { &out.stdout } else { &out.stderr };
        bail!("{name} failed: {}", String::from_utf8_lossy(cut(text, text.len().saturating_sub(400), 400)).trim());
    }
    Ok(String::from_utf8_lossy(&out.stdout).trim().to_string())
}

/// SKY_DM names another mapper (tests); else this binary does it.
fn mapper(args: &[&str]) -> Result<String> {
    match env::var("SKY_DM") {
        Ok(tool) => run(&[&[tool.as_str()], args].concat()),
        Err(_) => {
            let exe = env::current_exe()?;
            run(&[&[exe.to_str().context("path is not UTF-8")?, "dm"], args].concat())
        }
    }
}

fn work() -> String {
    env::var("WORK").unwrap_or_else(|_| "/data/local/tmp/sky_vlog".into())
}

fn map_super(imgtool: &str) -> Result<String> {
    run(&[imgtool, "unmap"])?;
    let out = run(&[imgtool, "map", "super"])?;
    Ok(out.lines().last().context("imgtool map printed no device")?.to_string())
}

type Table = HashMap<String, Option<(u64, u64)>>;

/// name -> (offset, size) in bytes, from the super's primary metadata, slot 0. None: not one linear piece.
fn partitions(dev: &str) -> Result<Table> {
    let mut f = fs::File::open(dev).with_context(|| dev.to_string())?;
    let mut at = |pos: u64, n: usize| -> Result<Vec<u8>> {
        f.seek(SeekFrom::Start(pos))?;
        let mut b = vec![0; n];
        f.read_exact(&mut b).context("the test super is too short")?;
        Ok(b)
    };
    ensure!(u32le(&at(4096, 4)?, 0)? == 0x616C4467, "the test super has no partition table");
    let head = at(12288, 128)?;
    let (hsize, tsize) = (u32le(&head, 8)?, u32le(&head, 44)?);
    ensure!(u32le(&head, 0)? == 0x414C5030 && (128..=4096).contains(&hsize) && tsize <= 1 << 20,
        "bad partition table header");
    let tables = at(12288 + hsize as u64, tsize)?;
    ensure!(Sha256::digest(&tables).as_slice() == &head[48..80], "partition table checksum is wrong");
    let (po, pn, ps) = (u32le(&head, 80)?, u32le(&head, 84)?, u32le(&head, 88)?);
    let (eo, es) = (u32le(&head, 92)?, u32le(&head, 100)?);
    let word64 = |o: usize| -> Result<u64> {
        Ok(u64::from_le_bytes(tables.get(o..o + 8).context("bad partition table")?.try_into()?))
    };
    let mut out = Table::new();
    for i in 0..pn {
        let p = po + i * ps;
        let name = tables.get(p..p + 36).context("bad partition table")?;
        let name = String::from_utf8_lossy(name).trim_end_matches('\0').to_string();
        let (first, count) = (u32le(&tables, p + 40)?, u32le(&tables, p + 44)?);
        let mut piece = None;
        if count == 1 {
            let e = eo + first * es;
            if u32le(&tables, e + 8)? == 0 {
                piece = Some((word64(e + 12)? * 512, word64(e)? * 512));
            }
        }
        out.insert(name, piece);
    }
    Ok(out)
}

struct Mounts<'a> {
    dev: &'a str,
    table: &'a Table,
    done: Vec<(String, String, bool)>,
}

impl<'a> Mounts<'a> {
    fn new(dev: &'a str, table: &'a Table) -> Self {
        Mounts { dev, table, done: Vec::new() }
    }

    fn add(&mut self, name: &str, writable: bool) -> Result<String> {
        let (off, size) = self.table.get(name).copied().flatten()
            .with_context(|| format!("no usable partition {name} in the test super"))?;
        let place = format!("{}/{name}", work());
        fs::create_dir_all(&place)?;
        let mapped = format!("sky_vlog_{name}");
        let (off, size) = (off.to_string(), size.to_string());
        let mut args = vec!["create", &mapped, self.dev, &off, &size];
        if !writable {
            args.push("ro");
        }
        let node = mapper(&args)?;
        self.done.push((name.into(), place.clone(), false));
        let mode = if writable { "rw" } else { "ro" };
        if let Err(e) = run(&["mount", "-t", "ext4", "-o", mode, &node, &place]) {
            ensure!(!writable, "{name} is not writable ext4, so nothing in it was changed. {e}");
            run(&["mount", "-t", "erofs", "-o", "ro", &node, &place])?; // Android 17 odm is erofs
        }
        if let Some(last) = self.done.last_mut() {
            last.2 = true;
        }
        Ok(place)
    }

    fn close(&mut self) -> bool {
        let mut ok = true;
        for (name, place, mounted) in self.done.drain(..).rev() {
            let undo = || -> Result<()> {
                if mounted {
                    run(&["umount", &place])?;
                }
                mapper(&["remove", &format!("sky_vlog_{name}")])?;
                fs::remove_dir(&place)?;
                Ok(())
            };
            if let Err(e) = undo() {
                ok = false;
                println!("WARNING: {e:#} (reboot the phone)");
            }
        }
        ok
    }
}

fn remove_work() {
    // remove_dir refuses a folder that is not empty
    let _ = fs::remove_dir(work());
}

fn rom_phone() -> Result<()> {
    crate::device::named(&run(&["getprop", "ro.product.device"])?)?;
    ensure!(run(&["getprop", "ro.boot.sky_loader"])?.is_empty(), "you are in the test boot; reboot to the main ROM");
    Ok(())
}

/// Write over a file in place: the same inode keeps its SELinux label.
fn overwrite(path: &str, data: &[u8]) -> Result<()> {
    let mut f = fs::OpenOptions::new().write(true).open(path).with_context(|| path.to_string())?;
    f.write_all(data)?;
    f.set_len(data.len() as u64)?;
    f.sync_all()?;
    Ok(())
}

// ---- vendor-log ----

fn without(data: &[u8], needle: &[u8]) -> Vec<u8> {
    let (mut out, mut i) = (Vec::new(), 0);
    while i < data.len() {
        if data[i..].starts_with(needle) {
            i += needle.len();
        } else {
            out.push(data[i]);
            i += 1;
        }
    }
    out
}

/// ueventd prefers this exact link name over the dm-N pattern, which gives dm_device.
fn label_misc(vendor: &str, undo: bool) -> Result<()> {
    let path = format!("{vendor}/{CONTEXTS}");
    let old = read(&path)?;
    let mut new = without(&old, MISC_LABEL);
    if !undo {
        if !new.ends_with(b"\n") {
            new.push(b'\n');
        }
        new.extend_from_slice(MISC_LABEL);
    }
    if new != old {
        overwrite(&path, &new)?;
    }
    Ok(())
}

/// A boot that gets further must not reach the real partitions.
fn check_fstab(vendor: &str) -> Result<()> {
    let mut entries = fs::read_dir(format!("{vendor}/etc"))?.collect::<std::io::Result<Vec<_>>>()?;
    entries.sort_by_key(|e| e.file_name());
    let mut data = false;
    for e in entries {
        let name = e.file_name().to_string_lossy().into_owned();
        if !name.starts_with("fstab") || e.file_type()?.is_symlink() {
            continue;
        }
        for line in String::from_utf8_lossy(&read(e.path())?).lines() {
            let f: Vec<&str> = line.split_whitespace().collect();
            if f.len() < 2 || f[0].starts_with('#') || !["/data", "/metadata", "/misc"].contains(&f[1]) {
                continue;
            }
            ensure!(!f[0].contains("/by-name/"),
                "{name} mounts the REAL {}. Do not boot the test ROM. Nothing changed.", f[1]);
            data |= f[1] == "/data";
        }
    }
    ensure!(data, "no vendor fstab with /data found. Nothing changed.");
    Ok(())
}

/// The partition whose precompiled policy init will use: odm's if it has one, else vendor's.
fn check_used(m: &mut Mounts, vendor: &str) -> Result<&'static str> {
    let (mut target, mut place) = ("vendor_a", vendor.to_string());
    if m.table.contains_key("odm_a") {
        let odm = m.add("odm_a", false)?;
        if Path::new(&odm).join(POLICY).exists() {
            (target, place) = ("odm_a", odm);
        }
    }
    ensure!(Path::new(&place).join(POLICY).exists(), "there is no precompiled policy. Nothing changed.");
    let mut plat = false;
    for (kind, part, folder) in [("plat", "system_a", "system/etc/selinux"),
        ("system_ext", "system_ext_a", "etc/selinux"), ("product", "product_a", "etc/selinux")] {
        let mine = format!("{place}/{POLICY}.{kind}_sepolicy_and_mapping.sha256");
        if !Path::new(&mine).exists() {
            continue;
        }
        let theirs = format!("{}/{folder}/{kind}_sepolicy_and_mapping.sha256", m.add(part, false)?);
        ensure!(Path::new(&theirs).exists() && read(&mine)?.trim_ascii() == read(&theirs)?.trim_ascii(),
            "{kind} policy checksum differs: init would ignore the edit. Nothing changed.");
        plat |= kind == "plat";
    }
    ensure!(plat, "no plat checksum beside the policy: init would ignore the edit. Nothing changed.");
    Ok(target)
}

fn find_magiskpolicy() -> Result<String> {
    for c in ["magiskpolicy", "/debug_ramdisk/magiskpolicy", "/sbin/magiskpolicy", "/data/adb/magisk/magiskpolicy"] {
        if c.starts_with('/') {
            if Path::new(c).is_file() {
                return Ok(c.into());
            }
        } else if let Some(p) = env::split_paths(&search_path()).map(|d| d.join(c)).find(|p| p.is_file()) {
            return Ok(p.to_string_lossy().into_owned());
        }
    }
    bail!("magiskpolicy not found")
}

fn label_only(dev: &str, undo: bool) -> Result<()> {
    let table = partitions(dev)?;
    let mut m = Mounts::new(dev, &table);
    let edit = |m: &mut Mounts| -> Result<()> {
        let vendor = m.add("vendor_a", true)?;
        if !undo {
            check_fstab(&vendor)?;
        }
        ensure!(Path::new(&vendor).join(CONTEXTS).is_file(), "vendor has no file_contexts. Nothing changed.");
        label_misc(&vendor, undo)?;
        // SAFETY: sync takes no arguments and cannot fail.
        unsafe { libc::sync() };
        Ok(())
    };
    let result = edit(&mut m);
    m.close();
    result
}

fn change_policy(m: &mut Mounts, tool: Option<&str>, undo: bool) -> Result<()> {
    let mut target = None;
    if !undo {
        let mut ro = Mounts::new(m.dev, m.table);
        let checked = (|| {
            let place = ro.add("vendor_a", false)?;
            check_fstab(&place)?;
            check_used(&mut ro, &place)
        })();
        // never let a cleanup problem hide why a check stopped
        let closed = ro.close();
        target = Some(checked?);
        ensure!(closed, "could not unmount after the check");
    }
    let vendor = m.add("vendor_a", true)?;
    // the backups are kept in vendor: it is our own filesystem and has free space
    let backup = |part: &str| format!("{vendor}/etc/sky_orig_policy_{part}");
    if undo {
        target = ["odm_a", "vendor_a"].into_iter().find(|t| Path::new(&backup(t)).exists());
    }
    let target = target.context("there is nothing to undo")?;
    println!("policy used by the test ROM: {target}");
    let root = if target == "vendor_a" { vendor.clone() } else { m.add(target, true)? };
    let policy = format!("{root}/{POLICY}");
    ensure!(Path::new(&vendor).join(CONTEXTS).is_file(), "vendor has no file_contexts. Nothing changed.");
    let orig = backup(target);
    let data = match tool {
        None => read(&orig)?,
        Some(tool) => {
            if !Path::new(&orig).exists() {
                fs::copy(&policy, format!("{orig}.tmp"))?;
                // on disk before the policy is touched: it is the only way back
                fs::File::open(format!("{orig}.tmp"))?.sync_all()?;
                fs::rename(format!("{orig}.tmp"), &orig)?;
                fs::File::open(format!("{vendor}/etc"))?.sync_all()?;
            }
            let new = format!("{}/policy", work());
            run(&[tool, "--load", &orig, "--save", &new, "permissive kernel"])?;
            let data = if Path::new(&new).exists() { read(&new)? } else { Vec::new() };
            ensure!(data.len() as u64 >= fs::metadata(&orig)?.len() / 2,
                "magiskpolicy did not write a usable policy");
            fs::remove_file(&new)?;
            data
        }
    };
    let written = overwrite(&policy, &data).and_then(|()| {
        ensure!(read(&policy)? == data, "read back differs");
        Ok(())
    });
    if let Err(e) = written {
        let restore = || -> Result<()> {
            if read(&policy)? != read(&orig)? {
                fs::copy(&orig, &policy)?;
            }
            Ok(())
        };
        restore().map_err(|again| {
            anyhow!("writing failed ({e:#}) and so did restoring ({again:#}): use Flash ROM before booting rom")
        })?;
        bail!("cannot write the policy in {target} ({e:#}); it is unchanged");
    }
    label_misc(&vendor, undo)?;
    if undo {
        fs::remove_file(&orig)?;
    }
    // SAFETY: as above.
    unsafe { libc::sync() };
    Ok(())
}

pub fn vendor_log(args: &[&str]) -> Result<()> {
    let only = args.contains(&"--label-only");
    let args: Vec<&str> = args.iter().copied().filter(|a| *a != "--label-only").collect();
    let (imgtool, undo) = match args.as_slice() {
        [i] => (*i, false),
        [i, "--undo"] => (*i, true),
        _ => bail!("usage: vendor-log IMGTOOL [--label-only] [--undo]"),
    };
    rom_phone()?;
    ensure!(Path::new(imgtool).is_file(), "imgtool not found: {imgtool}");
    let tool = if undo || only { None } else { Some(find_magiskpolicy()?) };
    let work = work();
    if Path::new(&work).is_dir() {
        // left by a stopped run: remove_dir cannot remove anything in use
        let clear = || -> std::io::Result<()> {
            for e in fs::read_dir(&work)? {
                fs::remove_dir(e?.path())?;
            }
            fs::remove_dir(&work)
        };
        clear().map_err(|_| anyhow!("{work} is in use; reboot the phone and run again"))?;
    }
    for part in PARTS {
        // a mapping left by a stopped run would hold the super open
        mapper(&["remove", &format!("sky_vlog_{part}")])?;
    }
    let dev = map_super(imgtool)?;
    let edit = || -> Result<()> {
        fs::create_dir_all(&work)?;
        if only {
            return label_only(&dev, undo);
        }
        let table = partitions(&dev)?;
        let mut m = Mounts::new(&dev, &table);
        let result = change_policy(&mut m, tool.as_deref(), undo);
        m.close();
        result
    };
    let result = edit();
    remove_work();
    let unmapped = run(&[imgtool, "unmap-image", "super"]);
    result?;
    unmapped?;
    println!("{}", match (only, undo) {
        (true, true) => "OK. Misc label removed.",
        (true, false) => "OK. Misc is labelled; SELinux policy not changed.",
        (false, true) => "OK. Original policy and labels restored.",
        (false, false) => "OK. kernel is permissive and the dummy misc is labelled in the test vendor.",
    });
    Ok(())
}

// ---- permissive ----

/// vendor_boot with the line added or removed: in the bootconfig (v4) or the kernel command line (v3).
fn edit(img: &[u8], undo: bool) -> Result<Vec<u8>> {
    let l = vendor_layout(img).context("the file on cust cannot be used")?;
    let page = 4096;
    if l.version == 3 {
        let key = b"androidboot.selinux=";
        let mut out = img.to_vec();
        let old = cut(img, 28, 2048).split(|&b| b == 0).next().unwrap_or_default();
        ensure!(!old.split(|&b| b == b' ').any(|w| w.starts_with(key) && w != LINE),
            "the ROM's command line already sets androidboot.selinux. Nothing changed.");
        edit_cmdline(&mut out, |w| w == LINE, if undo { b"" } else { LINE })?;
        return Ok(out);
    }
    let (start, size) = (l.bootconfig, l.bsize);
    let mut old = &img[start..start + size];
    while old.ends_with(b"\0") {
        old = &old[..old.len() - 1];
    }
    let mut new = Vec::new();
    for line in old.split_inclusive(|&b| b == b'\n' || b == b'\r') {
        if line.strip_suffix(b"\n").unwrap_or(line) == LINE {
            continue;
        }
        let key = line.split(|&b| b == b'=').next().unwrap_or_default().trim_ascii();
        ensure!(key != b"androidboot.selinux",
            "the ROM's bootconfig already sets androidboot.selinux. Nothing changed.");
        new.extend_from_slice(line);
    }
    if !undo {
        if !new.is_empty() && !new.ends_with(b"\n") {
            new.push(b'\n');
        }
        new.extend_from_slice(LINE);
        new.push(b'\n');
    }
    ensure!(new.len() <= 0x4000, "the bootconfig would be too big for the loader");
    let mut out = img[..start].to_vec();
    out.extend_from_slice(&new);
    out.resize(start + pad(new.len(), page), 0);
    out[2124..2128].copy_from_slice(&(new.len() as u32).to_le_bytes());
    Ok(out)
}

/// ro.*.build.type of the test system image.
fn build_type(imgtool: &str) -> Result<String> {
    for part in PARTS {
        mapper(&["remove", &format!("sky_vlog_{part}")])?;
    }
    let dev = map_super(imgtool)?;
    let look = || -> Result<String> {
        fs::create_dir_all(work())?;
        let table = partitions(&dev)?;
        let mut m = Mounts::new(&dev, &table);
        let found = (|| -> Result<String> {
            let place = m.add("system_a", false)?;
            let props = read(format!("{place}/system/build.prop"))?;
            String::from_utf8_lossy(&props).lines()
                .filter_map(|l| l.split_once('='))
                .find(|(k, _)| matches!(*k, "ro.system.build.type" | "ro.build.type"))
                .map(|(_, v)| v.trim().to_string())
                .context("the test system has no build type. Nothing changed.")
        })();
        m.close();
        found
    };
    let result = look();
    remove_work();
    let unmapped = run(&[imgtool, "unmap-image", "super"]);
    let kind = result?;
    unmapped?;
    Ok(kind)
}

pub fn permissive(args: &[&str]) -> Result<()> {
    let (imgtool, undo) = match args {
        [i] => (*i, false),
        [i, "--undo"] => (*i, true),
        _ => bail!("usage: permissive IMGTOOL [--undo]"),
    };
    rom_phone()?;
    if !undo {
        ensure!(Path::new(imgtool).is_file(), "imgtool not found: {imgtool}");
        let kind = build_type(imgtool)?;
        println!("test ROM build type: {kind}");
        ensure!(matches!(kind.as_str(), "userdebug" | "eng"), "a {kind} build ignores permissive. Nothing changed.");
    }
    let cust = env::var("SKY_CUST").unwrap_or_else(|_| "/mnt/cust".into());
    let device = env::var("SKY_CUST_DEV").unwrap_or_else(|_| "/dev/block/by-name/cust".into());
    fs::create_dir_all(&cust)?;
    run(&["mount", "-t", "ext4", &device, &cust])?;
    let change = || -> Result<()> {
        let path = format!("{cust}{}/vendor_boot.img", crate::rom::dir());
        let old = read(&path)?;
        let new = edit(&old, undo)?;
        if new != old {
            let temp = format!("{path}.new");
            let replace = || -> Result<()> {
                write(&temp, &new)?;
                ensure!(read(&temp)? == new, "the copy on cust reads back different; the old file is kept");
                fs::rename(&temp, &path)?;
                Ok(())
            };
            let result = replace();
            let _ = fs::remove_file(&temp);
            result?;
        }
        // SAFETY: sync takes no arguments and cannot fail.
        unsafe { libc::sync() };
        Ok(())
    };
    let result = change();
    let unmounted = run(&["umount", &cust]);
    result?;
    unmounted?;
    println!("{}", if undo { "OK. Permissive line removed." } else { "OK. The test ROM will boot with SELinux permissive." });
    Ok(())
}

#[cfg(test)]
#[path = "phone_tests.rs"]
mod tests;
