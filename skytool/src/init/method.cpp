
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
