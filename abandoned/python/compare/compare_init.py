#!/usr/bin/env python3
"""patch_init.py and skytool patch-init on the same sources. usage: compare_init.py SKYTOOL [SYSTEM_CORE_DIR...]
Always runs a small stand-in for the Android 17 layout; give real system/core checkouts too."""
import filecmp, os, shutil, subprocess, sys, tempfile
tool = os.path.abspath(sys.argv[1])
root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

def fn(name, args="", ret="void"):
    return "%s FirstStageMountAndroid::%s(%s) {\n    x();\n}\n\n" % (ret, name, args)

FAKE = {
    "first_stage_mount.cpp": "    GetSuperDeviceName(&devices);\n    if (IsDmLinearEnabled()) {\n        auto super_symlink = 1;\n"
                             "        LOG(ERROR) << \"realpath failed\";\n    }\n    rest();\n",
    "first_stage_mount.h": "int first_stage_dev_init_;\n",
    "first_stage_mount_android.h": "    bool CreateLogicalPartitions();\n",
    "first_stage_mount_android.cpp": "#include <libfiemap/image_manager.h>\n"
        "FirstStageMountAndroid::FirstStageMountAndroid(Fstab fstab, bool data_on_userdata)\n"
        "    : FirstStageMount(std::move(fstab)), data_on_userdata_(data_on_userdata) {}\n\n"
        + fn("DoCreateDevices", ret="bool") + fn("GetExtraBlockDevices", "std::set<std::string>* d")
        + fn("InitDmLinearBackingDevices", "int m", "bool") + fn("CreateLogicalPartitions", ret="bool")
        + fn("CreateSnapshotPartitions", "int* s", "bool") + fn("UseDsuIfPresent") + fn("MountOverlays"),
    "first_stage_init.cpp": "#include <android-base/logging.h>\n    InitKernelLogging(argv);\n",
    "reboot_utils.cpp": "void __attribute__((noreturn)) InitFatalReboot(int signal_number) {\n}\n",
}
bad = 0
with tempfile.TemporaryDirectory() as t:
    os.makedirs(t + "/fake17/init")
    for name, text in FAKE.items():
        open(t + "/fake17/init/" + name, "w").write(text)
    for src in [t + "/fake17"] + sys.argv[2:]:
        for flags in ([], ["--debug-log"]):
            res = []
            for i, cmd in enumerate(([sys.executable, root + "/abandoned/python/patch_init.py"], [tool, "patch-init"])):
                d = "%s/out%d" % (t, i)
                shutil.rmtree(d, ignore_errors=True)
                shutil.copytree(src, d)
                p = subprocess.run(cmd + flags + [d], capture_output=True)
                res.append((p.returncode == 0, d + "/init", p.stderr))
            (a, da, ea), (b, db, eb) = res
            names = sorted(set(os.listdir(da)) | set(os.listdir(db)))
            same = a == b and not any(filecmp.cmpfiles(da, db, names, shallow=False)[1:])
            bad += not same
            print(os.path.basename(src), *flags, "patched" if a else "refused", "same" if same else "DIFFERS")
            if not same or not a:
                print(ea[-300:], eb[-300:])
sys.exit(bad)
