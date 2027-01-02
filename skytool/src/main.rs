//! One tool for everything the app and the scripts do. Tests: tests/run.sh.
//! `rip` is the OTA ripper linked in, with the same arguments as before.
mod clean;
mod device;
mod dt;
mod images;
mod init_patch;
mod kernel;
mod phone;
mod port;
mod ramdisk;
mod rom;
mod rom_dtb;
mod sepolicy;
mod text;
mod tools;
mod trim;

use anyhow::{Result, bail};
use clap::Parser;
use std::{env, fs, io::Write};

fn main() {
    if let Err(e) = run() {
        eprintln!("STOP: {e:#}");
        std::process::exit(1);
    }
}

fn run() -> Result<()> {
    let args: Vec<String> = env::args().skip(1).collect();
    let words: Vec<&str> = args.iter().map(String::as_str).collect();
    rom::check_name(&rom::name())?;
    match words.as_slice() {
        ["rip", rest @ ..] => otaripper::cmd::Cmd::parse_from(
            std::iter::once("skytool rip").chain(rest.iter().copied()),
        )
        .run(),
        ["strip-bootconfig", input, output] => {
            let out = images::strip_bootconfig(fs::read(input)?)?;
            // never overwrites
            fs::File::create_new(output)?.write_all(&out)?;
            Ok(())
        }
        ["sums", boot, vendor] => {
            for (name, sum) in images::sums(&fs::read(boot)?, &fs::read(vendor)?)? {
                println!("  {name:<12} {sum:08X}");
            }
            Ok(())
        }
        ["patch-ramdisk", boot, init, output, build @ ..] if build.len() < 2 => {
            let out = ramdisk::patch_as(&fs::read(boot)?, &fs::read(init)?, build.first().copied())?;
            fs::File::create_new(output)?.write_all(&out)?;
            println!("written {output}");
            Ok(())
        }
        ["check", boot] => {
            if !ramdisk::patched(&fs::read(boot)?)? {
                bail!("boot.img lacks the patched init or ro.gsid.image_running=1");
            }
            Ok(())
        }
        ["sum1mb", file] => {
            println!("{:08X}", text::sum1mb(file)?);
            Ok(())
        }
        ["rom-info", boot] => {
            println!("{}", text::rom_info(&fs::read(boot)?)?);
            Ok(())
        }
        ["vbinfo", file] => {
            println!("{}", text::vbinfo(&fs::read(file)?)?.join("\n"));
            Ok(())
        }
        ["sky-fstab", input, output] => {
            fs::write(output, text::sky_fstab(&fs::read_to_string(input)?)?)?;
            Ok(())
        }
        ["rom-fstab", vendor] => {
            println!("{}", text::rom_fstab(&fs::read(vendor)?)?.join("\n"));
            Ok(())
        }
        ["fit-boot", input, output, size] if input != output => {
            let out = tools::fit_boot(&fs::read(input)?, size.parse()?)?;
            fs::File::create_new(output)?.write_all(&out)?;
            Ok(())
        }
        ["unloader", slot, stock, output] => {
            let out = tools::unload_with(&fs::read(slot)?, &fs::read(stock)?)?;
            fs::File::create_new(output)?.write_all(&out)?;
            println!("OK: wrote {output}");
            Ok(())
        }
        // with what patch-boot kept beside the loader (v0.2 and newer): no stock image needed
        ["unloader", slot, output] => {
            let out = port::unload(&fs::read(slot)?)?;
            fs::File::create_new(output)?.write_all(&out)?;
            println!("OK: wrote {output}");
            Ok(())
        }
        ["clean-log", file] => clean::run(file),
        ["cfg", rest @ ..] => rom::run(rest),
        ["make-super", dir, output] => tools::make_super(dir, output, false),
        ["make-super", "--run", dir, output] | ["make-super", dir, output, "--run"] => tools::make_super(dir, output, true),
        ["prop-guard", mode @ ("check" | "fix"), dir] => tools::prop_guard(dir.as_ref(), *mode == "fix"),
        ["build-id", ota, boot, vendor_boot] => tools::print_build_id(ota, boot, vendor_boot),
        ["pick-init", ota] => {
            println!("{}", tools::pick_init(ota, None, None)?);
            Ok(())
        }
        ["pick-init", ota, boot] => {
            println!("{}", tools::pick_init(ota, Some(boot), None)?);
            Ok(())
        }
        ["pick-init", ota, boot, vendor_boot] => {
            println!("{}", tools::pick_init(ota, Some(boot), Some(vendor_boot))?);
            Ok(())
        }
        // the phone this runs on; fails if this build is not for it
        ["device"] => {
            println!("{}", device::running()?.name);
            Ok(())
        }
        ["patch-boot", input, output] => port::patch_boot_files(input, output),
        ["vendor-fix", src, dst] => port::vendor_fix(src, dst),
        ["ramdisk-has", boot, mark] => {
            // exit 1 is "no" (bootlog.sh)
            if !port::ramdisk_has(boot, mark)? {
                std::process::exit(1);
            }
            Ok(())
        }
        ["change-init", work, init] => port::change_init(work, init),
        ["sky-rip", ota, work, ripper, imgtool] => port::sky_rip(ota, work, ripper, imgtool),
        ["trim-dt", rest @ ..] => trim::run(rest),
        ["dm", rest @ ..] => phone::dm(rest),
        ["boot-log", rest @ ..] => phone::boot_log(rest),
        ["prepare-dtb", rest @ ..] => dt::prepare(rest),
        ["patch-init", rest @ ..] => init_patch::run(rest),
        ["collect-dt", rest @ ..] => dt::collect(rest),
        ["rom-dtb", rest @ ..] => rom_dtb::run(rest),
        ["kernel-flash", rest @ ..] => kernel::run(rest),
        ["kernel-inside", rest @ ..] => kernel::inside::run(rest),
        _ => bail!("usage: skytool rip|device|cfg|clean-log|strip-bootconfig|sums|patch-ramdisk|check|sum1mb|rom-info|vbinfo|\
                    sky-fstab|rom-fstab|fit-boot|unloader|make-super|prop-guard|pick-init|build-id|trim-dt|rom-dtb|kernel-flash|kernel-inside|dm|boot-log|prepare-dtb|collect-dt|patch-init ..."),
    }
}
