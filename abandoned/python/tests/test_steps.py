import os, sys
import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import patch_init as p
tail = "    if (md != fstab_.end()) MountPartition(md, true /* erase_same_mounts */);\n"
for create in ("    if (!InitDevices() || !SkyMapImages()) x;\n",
               "    if (!FirstStageMount::DoCreateDevices() || !SkyMapImages()) {}\n"):
    # the same lines in AOSP code before and after ours must be left alone
    other = ("    auto& dm = android::dm::DeviceMapper::Instance();\n"
             "        if (!images || !images->MapAllImages(init)) {}\n" + tail)
    out = p.debug_steps(p.HELPERS + other + p.METHOD + create + tail + other)
    assert out.count(p.HELPERS.split("// Value")[0] + p.STEP_FN) == 1 and out.count(other) == 2
    assert out.count('SkyStep("') == 10 and out.index("static void SkyStep") < out.index('SkyStep("')
    assert out.index("10 device setup done") > out.index("9 mounting test metadata")
print("debug steps: ok")
