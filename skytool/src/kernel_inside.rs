//! kernel-inside: the same zips, flashed from INSIDE the dualbooted ROM, to that ROM only.
//! Kernel and dlkm ramdisk go into its files on cust. vendor_dlkm and system_dlkm are written in place, into the ROM's own super
//! image: proven by device-mapper, because the real super is a disk partition and never a device-mapper device.
use super::*;
use crate::phone::{mapper, partitions};
use std::os::fd::AsRawFd;
use std::path::PathBuf;

fn env_or(key: &str, default: &str) -> String {
    std::env::var(key).unwrap_or_else(|_| default.into())
}

fn sys() -> String {
    env_or("SKY_SYS", "/sys/block")
}

fn prop(name: &str) -> Result<String> {
    sh(&["getprop", name])
}

/// dm-N of the one device-mapper device with this name.
fn dm_named(name: &str) -> Result<String> {
    let mut found = Vec::new();
    for e in fs::read_dir(sys())? {
        let e = e?;
        let id = e.file_name().to_string_lossy().into_owned();
        if id.starts_with("dm-") && fs::read_to_string(e.path().join("dm/name")).is_ok_and(|n| n.trim() == name) {
            found.push(id);
        }
    }
    ensure!(found.len() == 1, "the ROM has {} device-mapper devices named {name}, expected one", found.len());
    Ok(found.remove(0))
}

/// Where a partition of the running ROM lies in its super image.
struct Place {
    name: String,
    device: String,
    offset: u64,
    size: u64,
}

fn place(part: &str, slot: &str) -> Result<Place> {
    let image = dm_named("super")?;
    let mounted = dm_named(&format!("{part}{slot}"))
        .with_context(|| format!("this ROM has no {part}: flash it from the main ROM"))?;
    let dir = Path::new(&sys()).join(&mounted);
    let under: Vec<String> = fs::read_dir(dir.join("slaves"))?
        .map(|e| Ok(e?.file_name().to_string_lossy().into_owned())).collect::<Result<_>>()?;
    ensure!(under == [image.clone()], "{part} does not lie in the ROM's own super image. Nothing written.");
    let device = format!("{}/{image}", env_or("SKY_DEV", "/dev/block"));
    let (offset, size) = partitions(&device)?.get(&format!("{part}_a")).copied().flatten()
        .with_context(|| format!("{part} is not one piece in the super image: flash it from the main ROM"))?;
    let sectors: u64 = fs::read_to_string(dir.join("size"))?.trim().parse()?;
    ensure!(sectors * 512 == size, "the partition table does not match the running {part}. Nothing written.");
    Ok(Place { name: part.into(), device, offset, size })
}

/// Do something with a mapping of our own. The one the ROM has mounted is read only.
fn mapped<T>(p: &Place, readonly: bool, work: impl FnOnce(&str) -> Result<T>) -> Result<T> {
    let name = format!("sky_kernel_{}", p.name);
    mapper(&["remove", &name])?;
    let (offset, size) = (p.offset.to_string(), p.size.to_string());
    let mut args = vec!["create", &name, &p.device, &offset, &size];
    if readonly {
        args.push("ro");
    }
    let node = mapper(&args)?;
    let result = work(&node);
    let removed = mapper(&["remove", &name]);
    let value = result?;
    removed?;
    Ok(value)
}

fn read_part(p: &Place) -> Result<Vec<u8>> {
    mapped(p, true, |node| {
        let mut out = Vec::new();
        fs::File::open(node)?.take(p.size).read_to_end(&mut out)?;
        ensure!(out.len() as u64 == p.size, "{} is cut short", p.name);
        Ok(out)
    })
}

/// `data`, then zeros to the end of the partition. Read back from the chip, not from memory.
fn write_part(p: &Place, data: &[u8]) -> Result<()> {
    mapped(p, false, |node| {
        let mut f = fs::OpenOptions::new().read(true).write(true).open(node)?;
        f.write_all(data)?;
        std::io::copy(&mut std::io::repeat(0).take(p.size - data.len() as u64), &mut f)?;
        f.sync_all()?;
        // SAFETY: the descriptor is open; this only drops clean pages.
        unsafe { libc::posix_fadvise(f.as_raw_fd(), 0, 0, libc::POSIX_FADV_DONTNEED) };
        let mut got = Vec::new();
        fs::File::open(node)?.take(p.size).read_to_end(&mut got)?;
        ensure!(got.len() as u64 == p.size && got.starts_with(data) && got[data.len()..].iter().all(|&b| b == 0),
            "{} reads back different", p.name);
        Ok(())
    })
}

/// cust as a device. by-name/cust may be /dev/null here: our Magisk hides the real partitions from the ROM.
fn cust_device() -> Result<(String, Option<PathBuf>)> {
    if let Ok(given) = std::env::var("SKY_CUST_DEV") {
        return Ok((given, None));
    }
    for e in fs::read_dir("/sys/class/block")? {
        let text = fs::read_to_string(e?.path().join("uevent")).unwrap_or_default();
        let get = |key: &str| text.lines().find_map(|l| l.strip_prefix(key));
        if get("PARTNAME=") == Some("cust")
            && let (Some(major), Some(minor)) = (get("MAJOR="), get("MINOR="))
        {
            let node = "/dev/sky_kernel_cust";
            let _ = fs::remove_file(node);
            let path = CString::new(node)?;
            // SAFETY: a NUL terminated path and plain numbers.
            let code = unsafe {
                libc::mknod(path.as_ptr(), libc::S_IFBLK | 0o600, libc::makedev(major.parse()?, minor.parse()?))
            };
            ensure!(code == 0, "mknod: {}", std::io::Error::last_os_error());
            return Ok((node.into(), Some(node.into())));
        }
    }
    bail!("the phone has no partition cust")
}

fn change(files: &HashMap<String, Vec<u8>>, slot: &str) -> Result<()> {
    let rom = format!("{}{}", cust(), crate::rom::dir());
    let cfg_path = format!("{}/multiboot/boot.cfg", cust());
    let old = [read(format!("{rom}/{}", IMAGES[0]))?, read(format!("{rom}/{}", IMAGES[1]))?];
    let old_cfg = String::from_utf8(read(&cfg_path)?)?;
    let clean = read(format!("{rom}/{CLEAN}")).ok();
    let mut new = old.clone();
    let mut new_clean = None;
    if let Some(f) = files.get("kernel") {
        let kernel = raw_kernel(f)?;
        new[0] = trim::trim_boot(&replace_kernel(&old[0], &kernel)?)?;
        new_clean = clean_with(&old[0], clean.as_deref(), &kernel)?;
    }
    check_boot(&new[0], &old[0], clean.as_deref())?;
    if let Some(f) = files.get("dlkm") {
        new[1] = new_vendor_boot(&old[1], Some(f), &[], None)?;
    }
    let text = new_cfg(&old_cfg, &sums(&new[0], &new[1])?);
    let mut outputs: Vec<(&str, &[u8])> = (0..2).filter(|&i| new[i] != old[i]).map(|i| (IMAGES[i], new[i].as_slice())).collect();
    if let Some(c) = &new_clean {
        outputs.push((CLEAN, c));
    }
    let need = outputs.iter().map(|o| o.1.len() as u64).sum::<u64>() + (1 << 20);
    ensure!(free(&cust())? > need, "cust is too full");

    // every partition is checked before the first one is written
    let mut parts = Vec::new();
    for n in DLKM {
        let Some(data) = files.get(n) else { continue };
        let p = place(n, slot)?;
        let kind = fs_type(cut(data, 0, 2048)).with_context(|| format!("{n} image must be a raw (not sparse) erofs or ext4 image"))?;
        ensure!(data.len() as u64 <= p.size, "{n} is {} KiB, and the ROM's partition has {} KiB: flash it from the main ROM",
            data.len() >> 10, p.size >> 10);
        let before = read_part(&p)?;
        let old_kind = fs_type(cut(&before, 0, 2048));
        ensure!(old_kind == Some(kind), "{n} is {kind} but the ROM uses {}", old_kind.unwrap_or("an unknown file system"));
        parts.push((p, data, before));
    }
    if files.contains_key("kernel") && !(files.contains_key("dlkm") || !parts.is_empty()) {
        println!("NOTE: the modules are unchanged. They must match the new kernel.");
    }

    let backup = backup();
    fs::create_dir_all(&backup)?;
    for (i, data) in old.iter().enumerate() {
        write(format!("{backup}/{}", IMAGES[i]), data)?;
    }
    write(format!("{backup}/boot.cfg"), old_cfg.as_bytes())?;
    for (p, _, before) in &parts {
        write(format!("{backup}/{}.img", p.name), before)?;
    }
    println!("old files saved in {backup}");

    let mut done = 0;
    let written = (|| -> Result<()> {
        for (p, data, _) in &parts {
            done += 1;
            println!("writing {}...", p.name);
            write_part(p, data)?;
        }
        println!("writing {} files to cust...", outputs.len());
        put_files(&rom, &outputs, &cfg_path, &text, &old_cfg)
    })();
    if let Err(e) = written {
        // the old kernel must keep its modules
        for (p, _, before) in &parts[..done] {
            write_part(p, before).with_context(|| format!("{e:#}, and {} could not be put back: use Flash ROM in the main ROM", p.name))?;
        }
        return Err(e);
    }
    Ok(())
}

pub fn run(args: &[&str]) -> Result<()> {
    let [zip_path] = args else { bail!("usage: kernel-inside ZIP   (in the dualbooted ROM, as root)") };
    let device = crate::device::running()?.name;
    let rom = prop("ro.boot.sky_loader")?;
    ensure!(!rom.is_empty(), "this is the main ROM. Open this app in the dualbooted ROM, or use BootDeck here");
    crate::rom::check_name(&rom)?;
    // SAFETY: skytool has one thread here.
    unsafe { std::env::set_var("SKY_ROM", &rom) };
    let slot = prop("ro.boot.slot_suffix")?;
    ensure!(slot == "_a" || slot == "_b", "bad slot: {slot}");
    let (plan, files) = open_zip(zip_path, device)?;
    for target in plan.files.iter().map(|f| f.0.as_str()).filter(|t| !["kernel", "dlkm", "vendor_dlkm", "system_dlkm"].contains(t)) {
        bail!("{target} cannot be changed from inside the ROM: flash this zip with BootDeck in the main ROM. Nothing written.");
    }
    ensure!(plan.removed.is_empty(), "partitions cannot be removed from inside the ROM: use BootDeck in the main ROM. Nothing written.");
    let (node, ours) = cust_device()?;
    let cust = cust();
    fs::create_dir_all(&cust)?;
    let result = sh(&["mount", "-t", "ext4", &node, &cust]).and_then(|_| {
        let result = change(&files, &slot);
        // SAFETY: sync takes no arguments and cannot fail.
        unsafe { libc::sync() };
        let unmounted = sh(&["umount", &cust]);
        result?;
        unmounted
    });
    if let Some(path) = ours {
        let _ = fs::remove_file(path);
    }
    result?;
    println!("Flashed to {rom}. Restart to use the new kernel.");
    Ok(())
}
