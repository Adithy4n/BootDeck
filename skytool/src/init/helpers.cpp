
// ---- sky test ROM ----
// A value ABL or the loader passed on: from the bootconfig, or from the kernel command line on a
// phone without one (pipa, boot header v3). Not found is fatal.
static std::string SkyBootValue(const std::string& name) {
    std::string text;
    std::string key = "\nandroidboot." + name + " = \"";
    if (android::base::ReadFileToString("/proc/bootconfig", &text)) {
        text = "\n" + text;
        auto a = text.find(key);
        if (a != std::string::npos) {
            a += key.size();
            auto b = text.find('"', a);
            if (b == std::string::npos) LOG(FATAL) << "sky: bad " << name;
            return text.substr(a, b - a);
        }
    }
    if (!android::base::ReadFileToString("/proc/cmdline", &text)) LOG(FATAL) << "sky: no command line";
    key = " androidboot." + name + "=";
    text = " " + text;
    auto a = text.find(key);
    if (a == std::string::npos) LOG(FATAL) << "sky: no " << name << ": not booted by the sky loader";
    a += key.size();
    return text.substr(a, text.find_first_of(" \n", a) - a);
}

// Value of androidboot.sky_loader (the boot.cfg entry name). Anything odd is fatal.
static std::string SkySlot() {
    auto s = SkyBootValue("sky_loader");
    if (s.empty() || s.size() > 32 ||
        s.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_") != std::string::npos) {
        LOG(FATAL) << "sky: bad slot name";
    }
    return s;
}

// The phone's active slot, "_a" or "_b". The test super is always built with "_a" names.
static char SkyActiveSlot() {
    const auto s = SkyBootValue("slot_suffix");
    if (s != "_a" && s != "_b") LOG(FATAL) << "sky: bad slot suffix";
    return s[1];
}

