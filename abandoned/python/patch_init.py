#!/usr/bin/env python3
"""Patch AOSP first-stage init (Android 16 or 17 layout) for the test ROM. usage: patch_init.py [--debug-log] SYSTEM_CORE_DIR
--debug-log: also save the kernel log to cust (ramdisk/sky_log.h). Without it nothing changes.
This init is for test ramdisks only: without androidboot.sky_loader it reboots."""
import os
import sys

HELPERS = r'''
// ---- sky test ROM ----
// Value of androidboot.sky_loader (the boot.cfg entry name). Anything odd is fatal.
static std::string SkySlot() {
    std::string bc, key = "\nandroidboot.sky_loader = \"";
    if (!android::base::ReadFileToString("/proc/bootconfig", &bc)) LOG(FATAL) << "sky: no bootconfig";
    bc = "\n" + bc;
    auto a = bc.find(key);
    if (a == std::string::npos) LOG(FATAL) << "sky: not booted by the sky loader";
    a += key.size();
    auto b = bc.find('"', a);
    if (b == std::string::npos) LOG(FATAL) << "sky: bad slot";
    auto s = bc.substr(a, b - a);
    if (s.empty() || s.size() > 32 ||
        s.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_") != std::string::npos) {
        LOG(FATAL) << "sky: bad slot name";
    }
    return s;
}

// The phone's active slot, "_a" or "_b". The test super is always built with "_a" names.
static char SkyActiveSlot() {
    std::string bc, key = "\nandroidboot.slot_suffix = \"_";
    if (!android::base::ReadFileToString("/proc/bootconfig", &bc)) LOG(FATAL) << "sky: no bootconfig";
    bc = "\n" + bc;
    auto a = bc.find(key);
    if (a == std::string::npos || a + key.size() >= bc.size()) LOG(FATAL) << "sky: no slot suffix";
    char c = bc[a + key.size()];
    if (c != 'a' && c != 'b') LOG(FATAL) << "sky: bad slot suffix";
    return c;
}

'''

METHOD = r'''
// Map the test images from /data/gsi/test/<slot> and point everything at them.
bool FirstStageMountVBootV2::SkyMapImages() {
    const std::string slot = SkySlot();
    const char* md = "/mnt/sky_md";
    if (mkdir(md, 0700) != 0) PLOG(FATAL) << "sky: mkdir";
    const char* real = "/dev/block/by-name/metadata";
    constexpr unsigned long kFlags = MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC;
    if (mount(real, md, "ext4", kFlags, "noload") != 0 &&
        mount(real, md, "f2fs", kFlags, "norecovery") != 0) {
        PLOG(FATAL) << "sky: cannot mount real metadata read-only";
    }
    {
        auto images = android::fiemap::ImageManager::Open(std::string(md) + "/gsi/test/" + slot,
                                                         "/data/gsi/test/" + slot);
        auto init = [this](std::set<std::string> devices) -> bool {
            if (devices != std::set<std::string>{"userdata"}) return false;
            return InitRequiredDevices(std::move(devices));
        };
        if (!images || !images->MapAllImages(init)) LOG(FATAL) << "sky: cannot map images";
    }
    if (umount(md) != 0) PLOG(FATAL) << "sky: cannot unmount real metadata";

    auto& dm = android::dm::DeviceMapper::Instance();
    auto path_of = [&](const std::string& name) -> std::string {
        std::string path;
        if (!dm.GetDmDevicePathByName(name, &path) || !block_dev_init_.InitDmDevice(path)) {
            LOG(FATAL) << "sky: missing test image " << name;
        }
        return path;
    };
    super_path_ = path_of("super");
    const auto metadata_path = path_of("metadata");
    const auto userdata_path = path_of("userdata_sky");
    const auto misc_path = path_of("misc");
    for (auto& entry : fstab_) {
        if (entry.mount_point == "/metadata") entry.blk_device = metadata_path;
        if (entry.mount_point == "/data") entry.blk_device = userdata_path;
        if (entry.mount_point == "/misc") entry.blk_device = misc_path;
    }

    // Partition table of the TEST super only. It must not reach any other device.
    auto lp = android::fs_mgr::ReadCurrentMetadata(super_path_);
    if (!lp || lp->block_devices.size() != 1) LOG(FATAL) << "sky: bad test super";
    // Rename in memory only, so fstab's slotselect finds the test partitions on either slot.
    const char suffix = SkyActiveSlot();
    for (auto& p : lp->partitions) {
        const size_t n = strnlen(p.name, sizeof(p.name));
        if (n >= 2 && p.name[n - 2] == '_' && p.name[n - 1] == 'a') p.name[n - 1] = suffix;
    }
    if (!android::fs_mgr::CreateLogicalPartitions(*lp.get(), super_path_)) {
        LOG(FATAL) << "sky: cannot create test partitions";
    }
    return true;
}
'''

VENDOR_EXT4 = '    // The test vendor is rebuilt as ext4: try it if the fstab only lists another type.\n    for (size_t i = 0; i < fstab_.size(); i++) {\n        if (fstab_[i].mount_point != "/vendor") continue;\n        if (std::none_of(fstab_.begin(), fstab_.end(), [](const auto& e) {\n                return e.mount_point == "/vendor" && e.fs_type == "ext4";\n            })) {\n            auto ext4 = fstab_[i];\n            ext4.fs_type = "ext4";\n            ext4.fs_options.clear();\n            fstab_.insert(fstab_.begin() + i + 1, ext4);\n        }\n        break;\n    }\n'

def patch(src):
    def sub(old, new):
        nonlocal src
        if src.count(old) != 1:
            sys.exit(f"patch_init: anchor found {src.count(old)} times: {old!r}")
        src = src.replace(old, new)

    sub("#include <libfiemap/image_manager.h>\n",
        "#include <libfiemap/image_manager.h>\n#include <libdm/dm.h>\n#include <sys/stat.h>\n")
    sub("class FirstStageMountVBootV2 : public FirstStageMount {",
        HELPERS + "class FirstStageMountVBootV2 : public FirstStageMount {")
    sub("    bool CreateLogicalPartitions();\n",
        "    bool CreateLogicalPartitions();\n    bool SkyMapImages();\n")
    # Never check test partitions against the main ROM's vbmeta.
    sub('        LOG(ERROR) << "Failed to read vbmeta partitions.";\n    }\n',
        '        LOG(ERROR) << "Failed to read vbmeta partitions.";\n    }\n'
        "    for (auto& entry : fstab_) {\n"
        "        entry.fs_mgr_flags.avb = false;\n"
        "        entry.avb_keys.clear();\n"
        "        entry.vbmeta_partition.clear();\n"
        "    }\n"
        "    vbmeta_partitions_.clear();\n" + VENDOR_EXT4)
    # Replace the whole stock DoCreateDevices: no snapshots, DSU or real super.
    a = src.index("bool FirstStageMountVBootV2::DoCreateDevices() {")
    b = src.index("bool FirstStageMountVBootV2::DoFirstStageMount() {")
    src = src[:a] + METHOD.lstrip("\n") + r'''
bool FirstStageMountVBootV2::DoCreateDevices() {
    if (!InitDevices() || !SkyMapImages()) LOG(FATAL) << "sky: device setup failed";
    auto md = std::find_if(fstab_.begin(), fstab_.end(),
                           [](const auto& e) { return e.mount_point == "/metadata"; });
    // A blank test metadata image fails here; second stage formats it.
    if (md != fstab_.end()) MountPartition(md, true /* erase_same_mounts */);
    return true;
}

''' + src[b:]
    # Real devices needed: userdata (holds the images) and metadata (their list). No super.
    sub("    GetSuperDeviceName(&devices);\n",
        '    devices.insert({"userdata", "metadata"});\n')
    a = src.index('    if (IsDmLinearEnabled()) {\n        auto super_symlink')
    b = src.index("    return true;\n}", a)
    src = src[:a] + src[b:]
    sub("    UseDsuIfPresent();\n", "")
    # overlayfs could put a scratch partition on the real super.
    sub("    // If we don't see /system or / in the fstab",
        "    return true;\n\n    // If we don't see /system or / in the fstab")
    sub('    for (const auto& entry : fstab_) {\n        if (entry.fs_type == "overlay") {\n'
        "            fs_mgr_mount_overlayfs_fstab_entry(entry);\n        }\n    }\n\n", "")
    return src

INCLUDES = "#include <android-base/file.h>\n#include <android-base/logging.h>\n#include <fs_mgr_dm_linear.h>\n#include <libdm/dm.h>\n#include <sys/mount.h>\n#include <sys/stat.h>\n"

def cut_function(src, signature, body):
    """Replace one top-level function (ends at the first '}' in column 0)."""
    if src.count(signature) != 1:
        sys.exit(f"patch_init: function found {src.count(signature)} times: {signature!r}")
    a = src.index(signature)
    b = src.index("\n}\n", a) + 3
    return src[:a] + body + src[b:]

def device_init_name(src, mount_header):
    """Android 17 QPR2 renamed FirstStageMount's block_dev_init_ to first_stage_dev_init_."""
    if "first_stage_dev_init_" not in mount_header:
        return src
    return src.replace("block_dev_init_.", "first_stage_dev_init_.")


def sub_once(src, old, new):
    if src.count(old) != 1:
        sys.exit(f"patch_init: anchor found {src.count(old)} times: {old!r}")
    return src.replace(old, new)

def debug_log(src):
    """first_stage_init.cpp: start the logger as soon as /dev/kmsg works, before modules and devices."""
    inc = "#include <android-base/logging.h>\n"
    src = sub_once(src, inc, inc + '#include "sky_log.h"\n')
    call = "    InitKernelLogging(argv);\n"
    return sub_once(src, call, call + "    SkyStartLog();\n")

def debug_reboot(src):
    """Give the logger time to save the error before init reboots."""
    sig = "void __attribute__((noreturn)) InitFatalReboot(int signal_number) {\n"
    return sub_once(src, sig, sig + "    sleep(2);  // sky debug log\n")

STEP_FN = '''#include <unistd.h>
// Debug only: name the step, then wait so the logger can save it before a freeze.
static void SkyStep(const char* what) {
    LOG(ERROR) << "sky: step " << what;
    sleep(2);
}

'''

def debug_steps(src):
    """Debug init: a marker before every step of the test device setup."""
    helper = "// Value of androidboot.sky_loader"
    src = sub_once(src, helper, STEP_FN + helper)
    # Search only from our own method on: AOSP has some of these lines elsewhere in the file too.
    at = src.index("// Map the test images from")
    head, src = src[:at], src[at:]
    create = "    if (!InitDevices() || " if "!InitDevices() || !SkyMapImages" in src \
        else "    if (!FirstStageMount::DoCreateDevices() || "
    for anchor, name in ((create, "1 making device nodes"),
                         ("    const std::string slot = SkySlot();", "2 device nodes done"),
                         ('    const char* real = "/dev/block/by-name/metadata";', "3 mounting real metadata"),
                         ("        auto images = android::fiemap::ImageManager::Open(", "4 opening images"),
                         ("        if (!images || !images->MapAllImages(init))", "5 mapping images"),
                         ("    auto& dm = android::dm::DeviceMapper::Instance();", "6 images mapped"),
                         ("    auto lp = android::fs_mgr::ReadCurrentMetadata(super_path_);", "7 reading test super"),
                         ("    if (!android::fs_mgr::CreateLogicalPartitions(*lp.get(), super_path_))",
                          "8 creating partitions"),
                         ("    if (md != fstab_.end()) MountPartition(md,", "9 mounting test metadata")):
        if anchor not in src:
            sys.exit(f"patch_init: step anchor missing: {anchor!r}")
        src = src.replace(anchor, '    SkyStep("%s");\n' % name + anchor, 1)
    done = "MountPartition(md, true /* erase_same_mounts */);\n"
    if done not in src:
        sys.exit("patch_init: end of device setup not found")
    return head + src.replace(done, done + '    SkyStep("10 device setup done");\n', 1)

def patch17_base(src):
    """Android 17, first_stage_mount.cpp: never look for the real super."""
    for old, new in (("    GetSuperDeviceName(&devices);\n", ""),):
        if src.count(old) != 1:
            sys.exit(f"patch_init: anchor found {src.count(old)} times: {old!r}")
        src = src.replace(old, new)
    start = "    if (IsDmLinearEnabled()) {\n        auto super_symlink"
    if src.count(start) != 1:
        sys.exit("patch_init: super lookup not found")
    a = src.index(start)
    b = src.index("\n    }\n", src.index("realpath failed", a)) + 7
    return src[:a] + src[b:]

def patch17_android(src, header):
    """Android 17, first_stage_mount_android.cpp and .h."""
    def sub(text, old, new):
        if text.count(old) != 1:
            sys.exit(f"patch_init: anchor found {text.count(old)} times: {old!r}")
        return text.replace(old, new)

    header = sub(header, "    bool CreateLogicalPartitions();\n",
                 "    bool CreateLogicalPartitions();\n    bool SkyMapImages();\n")
    src = sub(src, "#include <libfiemap/image_manager.h>\n",
              "#include <libfiemap/image_manager.h>\n" + INCLUDES)
    src = sub(src, "FirstStageMountAndroid::FirstStageMountAndroid(",
              HELPERS.lstrip("\n") + "FirstStageMountAndroid::FirstStageMountAndroid(")
    src = sub(src, ": FirstStageMount(std::move(fstab)), data_on_userdata_(data_on_userdata) {}\n",
              ": FirstStageMount(std::move(fstab)), data_on_userdata_(data_on_userdata) {\n"
              "    for (auto& entry : fstab_) {\n"
              "        entry.fs_mgr_flags.avb = false;\n"
              "        entry.avb_keys.clear();\n"
              "        entry.vbmeta_partition.clear();\n"
              "    }\n"
              "    vbmeta_partitions_.clear();\n" + VENDOR_EXT4 +
              "}\n")
    method = METHOD.lstrip("\n").replace("FirstStageMountVBootV2::", "FirstStageMountAndroid::")
    src = cut_function(src, "bool FirstStageMountAndroid::DoCreateDevices() {", method + r'''
bool FirstStageMountAndroid::DoCreateDevices() {
    if (!FirstStageMount::DoCreateDevices() || !SkyMapImages()) {
        LOG(FATAL) << "sky: device setup failed";
    }
    auto md = std::find_if(fstab_.begin(), fstab_.end(),
                           [](const auto& e) { return e.mount_point == "/metadata"; });
    // A blank test metadata image fails here; second stage formats it.
    if (md != fstab_.end()) MountPartition(md, true /* erase_same_mounts */);
    return true;
}
''')
    src = cut_function(src, "void FirstStageMountAndroid::GetExtraBlockDevices(",
        "void FirstStageMountAndroid::GetExtraBlockDevices(std::set<std::string>* devices) {\n"
        '    devices->insert({"userdata", "metadata"});\n}\n')
    # No snapshots and no DSU: drop their code.
    for sig in ("bool FirstStageMountAndroid::InitDmLinearBackingDevices(",
                "bool FirstStageMountAndroid::CreateLogicalPartitions() {",
                "bool FirstStageMountAndroid::CreateSnapshotPartitions("):
        src = cut_function(src, sig, "")
    src = cut_function(src, "void FirstStageMountAndroid::UseDsuIfPresent() {",
                       "void FirstStageMountAndroid::UseDsuIfPresent() {}\n")
    # overlayfs could put a scratch partition on the real super.
    src = cut_function(src, "void FirstStageMountAndroid::MountOverlays() {",
                       "void FirstStageMountAndroid::MountOverlays() {}\n")
    return src, header

if __name__ == "__main__":
    args = sys.argv[1:]
    debug = args[:1] == ["--debug-log"]
    if debug:
        args = args[1:]
    if len(args) != 1:
        sys.exit(__doc__)
    d = args[0] + "/init/"
    if os.path.exists(d + "first_stage_mount_android.cpp"):
        base = patch17_base(open(d + "first_stage_mount.cpp").read())
        src, header = patch17_android(open(d + "first_stage_mount_android.cpp").read(),
                                      open(d + "first_stage_mount_android.h").read())
        src = device_init_name(src, open(d + "first_stage_mount.h").read())
        files = {"first_stage_mount.cpp": base, "first_stage_mount_android.cpp": src,
                 "first_stage_mount_android.h": header}
    else:
        files = {"first_stage_mount.cpp": patch(open(d + "first_stage_mount.cpp").read())}
    if debug:
        main = "first_stage_mount_android.cpp" if "first_stage_mount_android.cpp" in files \
            else "first_stage_mount.cpp"
        files[main] = debug_steps(files[main])
        files["first_stage_init.cpp"] = debug_log(open(d + "first_stage_init.cpp").read())
        files["reboot_utils.cpp"] = debug_reboot(open(d + "reboot_utils.cpp").read())
        here = os.path.dirname(os.path.abspath(__file__))
        files["sky_log.h"] = open(os.path.join(here, "..", "..", "ramdisk", "sky_log.h")).read()
    for name, out in files.items():
        open(d + name, "w").write(out)
        print("patched", d + name)
