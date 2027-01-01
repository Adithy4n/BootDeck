    // The test vendor is rebuilt as ext4: try it if the fstab only lists another type.
    for (size_t i = 0; i < fstab_.size(); i++) {
        if (fstab_[i].mount_point != "/vendor") continue;
        if (std::none_of(fstab_.begin(), fstab_.end(), [](const auto& e) {
                return e.mount_point == "/vendor" && e.fs_type == "ext4";
            })) {
            auto ext4 = fstab_[i];
            ext4.fs_type = "ext4";
            ext4.fs_options.clear();
            fstab_.insert(fstab_.begin() + i + 1, ext4);
        }
        break;
    }
