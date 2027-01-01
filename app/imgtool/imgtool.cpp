// imgtool: allocate, write, verify and delete ROM images with AOSP libfiemap.
// Built by build-imgtool.yml from Android 16. Write and verify were seen working on a phone. Run as root.
#include <android-base/logging.h>
#include <android-base/unique_fd.h>
#include <fs_mgr_dm_linear.h>
#include <liblp/builder.h>
#include <liblp/liblp.h>
#include <liblp/partition_opener.h>
#include <linux/fs.h>
#include <sys/ioctl.h>
#include <libfiemap/image_manager.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

using android::fiemap::ImageManager;
using android::fiemap::IImageManager;

// libfiemap allows its test folder (/metadata/gsi/test/) to use these images.
// SKY_ROM=NAME picks the ROM (default rom). The same letters as tools/rom.sh, so it cannot leave the folder.
static std::string Prefix() {
    const char* env = getenv("SKY_ROM");
    const std::string rom = env && *env ? env : "rom";
    if (rom.size() > 32 || rom.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_") != std::string::npos) {
        fprintf(stderr, "bad SKY_ROM\n");
        exit(2);
    }
    return "test/" + rom;
}
static const std::string kPrefix = Prefix();

// A decimal number and nothing else.
static bool number(const char* s, uint64_t* out) {
    char* end = nullptr;
    errno = 0;
    *out = strtoull(s, &end, 10);
    return *s >= '0' && *s <= '9' && *end == 0 && errno == 0;
}

// Compare or copy exactly `size` bytes.
static bool transfer(int in, int out, off_t size, bool verify) {
    std::vector<char> a(1 << 20), b(1 << 20);
    while (size > 0) {
        size_t n = size < (off_t)a.size() ? size : a.size();
        for (size_t got = 0; got < n;) {
            ssize_t r = read(in, a.data() + got, n - got);
            if (r < 0 && errno == EINTR) continue;
            if (r <= 0) return false;
            got += r;
        }
        for (size_t done = 0; done < n;) {
            ssize_t r = verify ? read(out, b.data() + done, n - done)
                               : write(out, a.data() + done, n - done);
            if (r < 0 && errno == EINTR) continue;
            if (r <= 0) return false;
            done += r;
        }
        if (verify && memcmp(a.data(), b.data(), n)) return false;
        size -= n;
    }
    return verify || fsync(out) == 0;
}

// Says which step of "layout" failed; errno may be stale if the step logs its own error.
static int fail(const char* step) {
    fprintf(stderr, "layout failed: %s (errno: %s)\n", step, strerror(errno));
    return 1;
}

// The table calls its block device "super", which liblp resolves to /dev/block/by-name/super:
// the REAL super. This opener sends every such lookup to the test image instead.
class TestSuperOpener : public android::fs_mgr::PartitionOpener {
  public:
    explicit TestSuperOpener(const std::string& path) : path_(path) {}
    android::base::unique_fd Open(const std::string& name, int flags) const override {
        return PartitionOpener::Open(redirect(name), flags);
    }
    bool GetInfo(const std::string& name, android::fs_mgr::BlockDeviceInfo* info) const override {
        return PartitionOpener::GetInfo(redirect(name), info);
    }
    std::string GetDeviceString(const std::string& name) const override {
        return PartitionOpener::GetDeviceString(redirect(name));
    }

  private:
    std::string redirect(const std::string& name) const { return name == "super" ? path_ : name; }
    const std::string path_;
};

// Partition table inside the TEST super, mapped as sky_<name> so nothing mistakes it for the real one.
static int sky_layout(ImageManager& im, int count, char** specs) {
    using namespace android::fs_mgr;
    std::string super;
    if (!im.MapImageDevice("super", std::chrono::seconds(10), &super)) return fail("map the super image");
    uint64_t size = 0;
    android::base::unique_fd fd(open(super.c_str(), O_RDONLY | O_CLOEXEC));
    if (fd < 0 || ioctl(fd.get(), BLKGETSIZE64, &size)) return fail("read the super size");
    fd.reset();
    auto builder = MetadataBuilder::New(size, 65536, 2);
    if (!builder || !builder->AddGroup("test_a", 0)) return fail("start the partition table");
    for (int i = 0; i < count; i++) {
        std::string spec = specs[i];
        auto eq = spec.find('=');
        uint64_t bytes = 0;
        if (eq == std::string::npos || !number(spec.c_str() + eq + 1, &bytes) || bytes == 0) {
            fprintf(stderr, "bad partition: %s (want NAME=BYTES)\n", spec.c_str());
            return 2;
        }
        auto* part = builder->AddPartition(spec.substr(0, eq), "test_a", LP_PARTITION_ATTR_READONLY);
        if (!part || !builder->ResizePartition(part, bytes)) {
            fprintf(stderr, "no room for %s\n", spec.c_str());
            return 1;
        }
    }
    auto table = builder->Export();
    const TestSuperOpener opener(super);
    if (!table || !FlashPartitionTable(opener, super, *table)) return fail("write the partition table");
    for (const auto& p : table->partitions) {
        CreateLogicalPartitionParams params;
        params.block_device = super;
        params.partition_opener = &opener;
        params.metadata = table.get();
        params.partition = &p;
        params.force_writable = true;
        params.timeout_ms = std::chrono::seconds(10);
        params.device_name = "sky_" + GetPartitionName(p);
        std::string path;
        if (!CreateLogicalPartition(params, &path)) return fail(("map " + params.device_name).c_str());
        printf("%s\n", path.c_str());
    }
    return 0;
}

static int sky_unmap(ImageManager& im) {
    using namespace android::fs_mgr;
    std::string super;
    if (!im.GetMappedImageDevice("super", &super)) return 0;
    bool ok = true;
    if (auto table = ReadMetadata(super, 0)) {
        for (const auto& p : table->partitions) ok = DestroyLogicalPartition("sky_" + GetPartitionName(p)) && ok;
    }
    return im.UnmapImageDevice("super") && ok ? 0 : 1;
}

int main(int argc, char** argv) {
    // libfiemap, libdm and liblp errors go to the app's log, not only to logcat
    android::base::InitLogging(argv, android::base::StderrLogger);
    std::string cmd = argc > 1 ? argv[1] : "";
    // the scripts ask this first: an older imgtool ignores SKY_ROM and would change the first ROM
    if (cmd == "which" && argc == 2) {
        puts(kPrefix.c_str());
        return 0;
    }
    if ((cmd == "layout" && argc > 2) || cmd == "unmap") {
        auto images = ImageManager::Open(kPrefix);
        if (!images) return 1;
        return cmd == "unmap" ? sky_unmap(*images) : sky_layout(*images, argc - 2, argv + 2);
    }
    // the whole super as one block device, for lpunpack
    if ((cmd == "map" || cmd == "unmap-image") && argc == 3) {
        auto images = ImageManager::Open(kPrefix);
        if (!images) return 1;
        if (cmd == "unmap-image") return images->UnmapImageDevice(argv[2]) ? 0 : 1;
        std::string path;
        if (!images->MapImageDevice(argv[2], std::chrono::seconds(10), &path)) return 1;
        printf("%s\n", path.c_str());
        return 0;
    }
    bool needs_file = cmd == "write" || cmd == "verify";
    if (!((needs_file || cmd == "create") && argc == 4) && !(cmd == "delete" && argc == 3)) {
        fprintf(stderr, "usage: imgtool write|verify NAME FILE | create NAME SIZE_MB | delete NAME | map NAME | unmap-image NAME\n");
        return 2;
    }
    const std::string name = argv[2];
    auto im = ImageManager::Open(kPrefix);
    if (!im) return 1;
    if (cmd == "delete") return im->DeleteBackingImage(name) ? 0 : 1;

    if (cmd == "create") {
        // Blank (all zero) image, so Android can format it. Never overwrites.
        uint64_t mb = 0;
        if (!number(argv[3], &mb) || mb == 0 || mb > 65536) { fprintf(stderr, "bad size\n"); return 2; }
        if (im->BackingImageExists(name)) { fprintf(stderr, "image exists\n"); return 1; }
        // super gets its table and partitions written afterwards, so zero filling it is wasted work
        auto flags = name == "super" ? IImageManager::CREATE_IMAGE_DEFAULT
                                     : IImageManager::CREATE_IMAGE_ZERO_FILL;
        bool made = im->CreateBackingImage(name, mb << 20, flags,
                                           nullptr).is_ok();
        puts(made ? "OK" : "FAILED");
        return made ? 0 : 1;
    }

    int in = open(argv[3], O_RDONLY | O_CLOEXEC);
    struct stat st;
    if (in < 0 || fstat(in, &st) || st.st_size <= 0) return 1;
    // write never overwrites an existing image
    if (cmd == "write") {
        if (im->BackingImageExists(name)) { fprintf(stderr, "image exists\n"); return 1; }
        if (!im->CreateBackingImage(name, st.st_size, IImageManager::CREATE_IMAGE_DEFAULT, nullptr)
                     .is_ok()) {
            fprintf(stderr, "create failed\n");
            return 1;
        }
    }
    std::string dev;
    if (!im->MapImageDevice(name, std::chrono::seconds(10), &dev)) {
        if (cmd == "write") im->DeleteBackingImage(name);
        return 1;
    }
    int out = open(dev.c_str(), (cmd == "write" ? O_WRONLY : O_RDONLY) | O_CLOEXEC);
    bool ok = out >= 0 && transfer(in, out, st.st_size, cmd == "verify");
    if (out >= 0) close(out);
    close(in);
    ok = im->UnmapImageDevice(name) && ok;
    // a half written image must not stay: later runs would keep it as a good one
    if (!ok && cmd == "write" && !im->DeleteBackingImage(name)) {
        fprintf(stderr, "could not delete the unfinished image %s: delete it before any test boot\n", name.c_str());
    }
    puts(ok ? "OK" : "FAILED");
    return ok ? 0 : 1;
}
