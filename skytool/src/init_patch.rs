//! patch-init: patch AOSP first-stage init (Android 16 or 17 layout) for the test ROM.
//! The C++ that is added lives in src/init/. The init is for test ramdisks only.
use anyhow::{Context, Result, bail, ensure};
use std::{fs, path::Path};

const HELPERS: &str = include_str!("init/helpers.cpp");
const METHOD: &str = include_str!("init/method.cpp");
const VENDOR_EXT4: &str = include_str!("init/vendor_ext4.cpp");
const INCLUDES: &str = include_str!("init/includes.cpp");
const STEP_FN: &str = include_str!("init/step_fn.cpp");
const SKY_LOG: &str = include_str!("../../ramdisk/sky_log.h");

const NO_AVB: &str = "    for (auto& entry : fstab_) {\n        entry.fs_mgr_flags.avb = false;\n        \
    entry.avb_keys.clear();\n        entry.vbmeta_partition.clear();\n    }\n    vbmeta_partitions_.clear();\n";
const MOUNT_MD: &str = "    auto md = std::find_if(fstab_.begin(), fstab_.end(),\n                           \
    [](const auto& e) { return e.mount_point == \"/metadata\"; });\n    \
    // A blank test metadata image fails here; second stage formats it.\n    \
    if (md != fstab_.end()) MountPartition(md, true /* erase_same_mounts */);\n    return true;\n}\n";
const SUPER_LOOKUP: &str = "    if (IsDmLinearEnabled()) {\n        auto super_symlink";

fn once(src: &str, old: &str) -> Result<usize> {
    let n = src.matches(old).count();
    ensure!(n == 1, "patch_init: anchor found {n} times: {old:?}");
    src.find(old).context("patch_init: anchor missing")
}

fn sub(src: &str, old: &str, new: &str) -> Result<String> {
    once(src, old)?;
    Ok(src.replacen(old, new, 1))
}

fn after(src: &str, from: usize, what: &str) -> Result<usize> {
    Ok(from + src[from..].find(what).with_context(|| format!("patch_init: not found: {what:?}"))?)
}

/// Replace one top-level function (ends at the first '}' in column 0).
fn cut_function(src: &str, signature: &str, body: &str) -> Result<String> {
    let a = once(src, signature)?;
    let b = after(src, a, "\n}\n")? + 3;
    Ok([&src[..a], body, &src[b..]].concat())
}

fn patch16(src: &str) -> Result<String> {
    let inc = "#include <libfiemap/image_manager.h>\n";
    let mut src = sub(src, inc, &format!("{inc}#include <libdm/dm.h>\n#include <sys/stat.h>\n"))?;
    let class = "class FirstStageMountVBootV2 : public FirstStageMount {";
    src = sub(&src, class, &format!("{HELPERS}{class}"))?;
    let decl = "    bool CreateLogicalPartitions();\n";
    src = sub(&src, decl, &format!("{decl}    bool SkyMapImages();\n"))?;
    // never check test partitions against the main ROM's vbmeta
    let fail = "        LOG(ERROR) << \"Failed to read vbmeta partitions.\";\n    }\n";
    src = sub(&src, fail, &format!("{fail}{NO_AVB}{VENDOR_EXT4}"))?;
    // replace the whole stock DoCreateDevices: no snapshots, DSU or real super
    let a = after(&src, 0, "bool FirstStageMountVBootV2::DoCreateDevices() {")?;
    let b = after(&src, 0, "bool FirstStageMountVBootV2::DoFirstStageMount() {")?;
    let create = "\nbool FirstStageMountVBootV2::DoCreateDevices() {\n    \
        if (!InitDevices() || !SkyMapImages()) LOG(FATAL) << \"sky: device setup failed\";\n";
    src = [&src[..a], METHOD.trim_start_matches('\n'), create, MOUNT_MD, "\n", &src[b..]].concat();
    // real devices needed: userdata (holds the images) and metadata (their list). No super.
    src = sub(&src, "    GetSuperDeviceName(&devices);\n", "    devices.insert({\"userdata\", \"metadata\"});\n")?;
    let a = after(&src, 0, SUPER_LOOKUP)?;
    let b = after(&src, a, "    return true;\n}")?;
    src.replace_range(a..b, "");
    src = sub(&src, "    UseDsuIfPresent();\n", "")?;
    // overlayfs could put a scratch partition on the real super
    let see = "    // If we don't see /system or / in the fstab";
    src = sub(&src, see, &format!("    return true;\n\n{see}"))?;
    sub(&src, "    for (const auto& entry : fstab_) {\n        if (entry.fs_type == \"overlay\") {\n            \
        fs_mgr_mount_overlayfs_fstab_entry(entry);\n        }\n    }\n\n", "")
}

/// Android 17, first_stage_mount.cpp: never look for the real super.
fn patch17_base(src: &str) -> Result<String> {
    let src = sub(src, "    GetSuperDeviceName(&devices);\n", "")?;
    let a = once(&src, SUPER_LOOKUP)?;
    let b = after(&src, after(&src, a, "realpath failed")?, "\n    }\n")? + 7;
    Ok([&src[..a], &src[b..]].concat())
}

/// Android 17, first_stage_mount_android.cpp and .h.
fn patch17_android(src: &str, header: &str) -> Result<(String, String)> {
    let decl = "    bool CreateLogicalPartitions();\n";
    let header = sub(header, decl, &format!("{decl}    bool SkyMapImages();\n"))?;
    let inc = "#include <libfiemap/image_manager.h>\n";
    let mut src = sub(src, inc, &format!("{inc}{INCLUDES}"))?;
    let ctor = "FirstStageMountAndroid::FirstStageMountAndroid(";
    src = sub(&src, ctor, &format!("{}{ctor}", HELPERS.trim_start_matches('\n')))?;
    let init = ": FirstStageMount(std::move(fstab)), data_on_userdata_(data_on_userdata) {";
    src = sub(&src, &format!("{init}}}\n"), &format!("{init}\n{NO_AVB}{VENDOR_EXT4}}}\n"))?;
    let method = METHOD.trim_start_matches('\n')
        .replace("FirstStageMountVBootV2::", "FirstStageMountAndroid::");
    let create = "\nbool FirstStageMountAndroid::DoCreateDevices() {\n    \
        if (!FirstStageMount::DoCreateDevices() || !SkyMapImages()) {\n        \
        LOG(FATAL) << \"sky: device setup failed\";\n    }\n";
    src = cut_function(&src, "bool FirstStageMountAndroid::DoCreateDevices() {",
        &[&method, create, MOUNT_MD].concat())?;
    src = cut_function(&src, "void FirstStageMountAndroid::GetExtraBlockDevices(",
        "void FirstStageMountAndroid::GetExtraBlockDevices(std::set<std::string>* devices) {\n    \
         devices->insert({\"userdata\", \"metadata\"});\n}\n")?;
    // no snapshots and no DSU: drop their code
    for signature in ["bool FirstStageMountAndroid::InitDmLinearBackingDevices(",
        "bool FirstStageMountAndroid::CreateLogicalPartitions() {",
        "bool FirstStageMountAndroid::CreateSnapshotPartitions("] {
        src = cut_function(&src, signature, "")?;
    }
    // overlayfs could put a scratch partition on the real super
    for name in ["UseDsuIfPresent", "MountOverlays"] {
        let signature = format!("void FirstStageMountAndroid::{name}() {{");
        src = cut_function(&src, &signature, &format!("{signature}}}\n"))?;
    }
    Ok((src, header))
}

/// Debug init: a marker before every step of the test device setup.
fn debug_steps(src: &str) -> Result<String> {
    let helper = "// Value of androidboot.sky_loader";
    let src = sub(src, helper, &format!("{STEP_FN}{helper}"))?;
    // search only from our own method on: AOSP has some of these lines elsewhere too
    let at = after(&src, 0, "// Map the test images from")?;
    let (head, tail) = src.split_at(at);
    let mut tail = tail.to_string();
    let create = if tail.contains("!InitDevices() || !SkyMapImages") {
        "    if (!InitDevices() || "
    } else {
        "    if (!FirstStageMount::DoCreateDevices() || "
    };
    for (anchor, name) in [(create, "1 making device nodes"),
        ("    const std::string slot = SkySlot();", "2 device nodes done"),
        ("    const char* real = \"/dev/block/by-name/metadata\";", "3 mounting real metadata"),
        ("        auto images = android::fiemap::ImageManager::Open(", "4 opening images"),
        ("        if (!images || !images->MapAllImages(init))", "5 mapping images"),
        ("    auto& dm = android::dm::DeviceMapper::Instance();", "6 images mapped"),
        ("    auto lp = android::fs_mgr::ReadCurrentMetadata(super_path_);", "7 reading test super"),
        ("    if (!android::fs_mgr::CreateLogicalPartitions(*lp.get(), super_path_))", "8 creating partitions"),
        ("    if (md != fstab_.end()) MountPartition(md,", "9 mounting test metadata")] {
        ensure!(tail.contains(anchor), "patch_init: step anchor missing: {anchor:?}");
        tail = tail.replacen(anchor, &format!("    SkyStep(\"{name}\");\n{anchor}"), 1);
    }
    let done = "MountPartition(md, true /* erase_same_mounts */);\n";
    ensure!(tail.contains(done), "patch_init: end of device setup not found");
    tail = tail.replacen(done, &format!("{done}    SkyStep(\"10 device setup done\");\n"), 1);
    Ok([head, &tail].concat())
}

pub fn run(args: &[&str]) -> Result<()> {
    let (debug, core) = match args {
        ["--debug-log", dir] => (true, *dir),
        [dir] => (false, *dir),
        _ => bail!("usage: patch-init [--debug-log] SYSTEM_CORE_DIR"),
    };
    let dir = Path::new(core).join("init");
    let load = |name: &str| fs::read_to_string(dir.join(name)).with_context(|| name.to_string());
    const BASE: &str = "first_stage_mount.cpp";
    const ANDROID: &str = "first_stage_mount_android.cpp";
    let mut files: Vec<(&str, String)> = Vec::new();
    let android = dir.join(ANDROID).exists();
    if android {
        let base = patch17_base(&load(BASE)?)?;
        let (mut src, header) = patch17_android(&load(ANDROID)?, &load("first_stage_mount_android.h")?)?;
        // Android 17 QPR2 renamed FirstStageMount's block_dev_init_
        if load("first_stage_mount.h")?.contains("first_stage_dev_init_") {
            src = src.replace("block_dev_init_.", "first_stage_dev_init_.");
        }
        files.extend([(BASE, base), (ANDROID, src), ("first_stage_mount_android.h", header)]);
    } else {
        files.push((BASE, patch16(&load(BASE)?)?));
    }
    if debug {
        let main = if android { ANDROID } else { BASE };
        for f in files.iter_mut().filter(|f| f.0 == main) {
            f.1 = debug_steps(&f.1)?;
        }
        let include = "#include <android-base/logging.h>\n";
        let mut init = sub(&load("first_stage_init.cpp")?, include, &format!("{include}#include \"sky_log.h\"\n"))?;
        let call = "    InitKernelLogging(argv);\n";
        init = sub(&init, call, &format!("{call}    SkyStartLog();\n"))?;
        // the last thing first-stage init does: every partition is mounted, no policy is loaded
        let next = "    const char* path = \"/system/bin/init\";\n";
        init = sub(&init, next, &format!("    SkyUsePolicy();\n{next}"))?;
        let signature = "void __attribute__((noreturn)) InitFatalReboot(int signal_number) {\n";
        let reboot = sub(&load("reboot_utils.cpp")?, signature, &format!("{signature}    sleep(2);  // sky debug log\n"))?;
        files.extend([("first_stage_init.cpp", init), ("reboot_utils.cpp", reboot), ("sky_log.h", SKY_LOG.into())]);
    }
    // every anchor was found: only now is anything written
    for (name, out) in files {
        let path = dir.join(name);
        fs::write(&path, out)?;
        println!("patched {}", path.display());
    }
    Ok(())
}
