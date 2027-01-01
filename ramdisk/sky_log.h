// sky boot logger, only in the logging init (skytool patch-init --debug-log). The normal init has nothing of this.
// A child of first-stage init copies the kernel log (the same text as dmesg, from kernel start)
// to /multiboot/lastboot.log on cust, and a second one runs the ROM's logcat (logd) into lastlogcat.log.
// It stays in the SELinux domain "kernel". On an enforcing ROM it needs the policy skytool boot-log makes, in which only that
// domain is permissive (SkyUsePolicy). It must never reboot the phone: no LOG(FATAL) in here.
#pragma once
#include <android-base/logging.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include <sys/wait.h>
#include <poll.h>
#include <time.h>
#include <initializer_list>
#include <string>

#ifndef SKY_LOG_KMSG
#define SKY_LOG_KMSG "/dev/kmsg"
#endif
#ifndef SKY_LOG_DIR
#define SKY_LOG_DIR "/dev/sky_log"  // under /dev: init deletes the old ramdisk root later
#endif
#ifndef SKY_LOG_DEVKMSG
#define SKY_LOG_DEVKMSG "/proc/sys/kernel/printk_devkmsg"
#endif
#ifndef SKY_LOG_CMDLINE
#define SKY_LOG_CMDLINE "/proc/cmdline"
#endif
#ifndef SKY_LOG_BOOTCONFIG
#define SKY_LOG_BOOTCONFIG "/proc/bootconfig"
#endif
#define SKY_LOG_FILE SKY_LOG_DIR "/multiboot/lastboot.log"
#define SKY_LOG_PREV SKY_LOG_DIR "/multiboot/prevboot.log"
#define SKY_LOGCAT_FILE SKY_LOG_DIR "/multiboot/lastlogcat.log"
#define SKY_LOGCAT_PREV SKY_LOG_DIR "/multiboot/prevlogcat.log"
#ifndef SKY_LOG_NS
#define SKY_LOG_NS "/proc/1/ns/mnt"  // where the ROM's /system and /apex are, once it has them
#endif
#ifndef SKY_LOG_SETNS
#define SKY_LOG_SETNS(fd) setns(fd, CLONE_NEWNS)
#endif
#ifndef SKY_LOG_LOGCAT
#define SKY_LOG_LOGCAT "/system/bin/logcat"
#endif
#ifndef SKY_LOG_SYS
#define SKY_LOG_SYS "/sys/class/block"
#endif
#define SKY_LOG_POLICY "/vendor/etc/sky_log_policy"
#define SKY_LOG_NODE "/dev/sky_cust"  // own node: init has not made the block devices yet
constexpr int kSkyLogWait = 600;  // 0.1 s each: wait up to about 1 minute for the storage driver
constexpr long kSkyLogMax = 10 * 1024 * 1024;  // each: kernel log and logcat
#ifndef SKY_LOG_ROUNDS
#define SKY_LOG_ROUNDS 60000  // 0.01 s each: stop after about 10 minutes
#endif
#ifndef SKY_LOG_SECONDS
#define SKY_LOG_SECONDS 600  // the same for logcat
#endif
constexpr int kSkyLogFast = 3000;  // for the first 30 s every record is saved at once, then once a second

// Replace the values of keys that identify the phone with ***.
static void SkyLogMask(std::string* s) {
    for (size_t eq = s->find('='); eq != std::string::npos; eq = s->find('=', eq + 1)) {
        size_t end = eq;
        while (end > 0 && (*s)[end - 1] == ' ') end--;
        size_t start = end;
        while (start > 0 && (*s)[start - 1] != ' ' && (*s)[start - 1] != '\n') start--;
        std::string key = s->substr(start, end - start);
        for (char& c : key) c = tolower(static_cast<unsigned char>(c));
        bool secret = false;
        for (const char* word : {"serial", "cpuid", "imei", "mac", "bdaddr"}) {
            if (key.find(word) != std::string::npos) secret = true;
        }
        if (!secret) continue;
        size_t from = eq + 1;
        while (from < s->size() && (*s)[from] == ' ') from++;
        bool quoted = from < s->size() && (*s)[from] == '"';
        if (quoted) from++;
        size_t to = from;
        while (to < s->size() && (*s)[to] != '\n' && (*s)[to] != (quoted ? '"' : ' ')) to++;
        s->replace(from, to - from, "***");
    }
}

// Put a whole /proc file, masked, under a title. A file that cannot be read says so.
static void SkyLogFile(int out, const char* title, const char* path) {
    std::string text;
    int in = open(path, O_RDONLY | O_CLOEXEC);
    if (in >= 0) {
        char buf[4096];
        for (ssize_t n; text.size() < 65536 && (n = read(in, buf, sizeof(buf))) > 0;) text.append(buf, n);
        close(in);
    }
    SkyLogMask(&text);
    if (text.empty()) text = "(not read)";
    if (text.back() != '\n') text += '\n';
    text = std::string("== ") + title + " ==\n" + text;
    if (write(out, text.data(), text.size()) < 0) PLOG(ERROR) << "sky: log: write failed";
}

// Copy kernel log records until the cap, the time limit or a write error.
static void SkyLogCopy(int in, int out, int rounds) {
    static const char head[] = "sky debug log\n";
    if (write(out, head, sizeof(head) - 1) < 0) return;
    SkyLogFile(out, "cmdline", SKY_LOG_CMDLINE);
    SkyLogFile(out, "bootconfig", SKY_LOG_BOOTCONFIG);
    static const char kernel[] = "== kernel log ==\n";
    if (write(out, kernel, sizeof(kernel) - 1) < 0) return;
    fdatasync(out);
    long total = 0;
    char buf[8192];  // one read() of /dev/kmsg is one record
    bool wrote = false;
    for (int i = 0; i < rounds; i++) {
        for (;;) {
            ssize_t n = read(in, buf, sizeof(buf));
            if (n < 0 && (errno == EPIPE || errno == EINTR)) continue;  // records were overwritten
            if (n <= 0) break;
            if (total + n > kSkyLogMax || write(out, buf, n) != n) {
                fdatasync(out);
                return;
            }
            total += n;
            wrote = true;
        }
        // a reset loses at most what came since; saving all the time would slow the boot down
        if (wrote && (i < kSkyLogFast || i % 100 == 0)) {
            fdatasync(out);
            wrote = false;
        }
        usleep(10000);
    }
    fdatasync(out);
}

static long SkyLogNow() {
    timespec ts = {};
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec;
}

// One run of the ROM's logcat, with its output in *fd. It starts in our own mount namespace, which
// has no /system: step into init's first. Before the ROM is that far this fails, and is tried again.
static pid_t SkyLogcatStart(int* fd, bool again) {
    int p[2];
    if (pipe2(p, O_CLOEXEC) != 0) return -1;
    pid_t pid = fork();
    if (pid == 0) {
        int ns = open(SKY_LOG_NS, O_RDONLY | O_CLOEXEC);
        if (ns < 0 || SKY_LOG_SETNS(ns) != 0 || access(SKY_LOG_LOGCAT, X_OK) != 0) _exit(127);
        dup2(p[1], STDOUT_FILENO);
        dup2(p[1], STDERR_FILENO);
        const char* env[] = {"PATH=/system/bin", "ANDROID_ROOT=/system", "ANDROID_DATA=/data", nullptr};
        // after a restart of logcat only what is new
        const char* first[] = {"logcat", "-b", "main,system,crash", "-v", "threadtime", nullptr};
        const char* next[] = {"logcat", "-b", "main,system,crash", "-v", "threadtime", "-T", "1", nullptr};
        execve(SKY_LOG_LOGCAT, const_cast<char**>(again ? next : first), const_cast<char**>(env));
        _exit(127);
    }
    close(p[1]);
    if (pid < 0) {
        close(p[0]);
        return -1;
    }
    *fd = p[0];
    return pid;
}

// logcat into its own file until the cap or the time limit. Never returns an error: it is only a log.
static void SkyLogcat(int seconds) {
    rename(SKY_LOGCAT_FILE, SKY_LOGCAT_PREV);
    int out = open(SKY_LOGCAT_FILE, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (out < 0) return;
    const long end = SkyLogNow() + seconds;
    long total = 0;
    bool full = false, seen = false;  // seen: logcat got logd's lines, not only an error
    while (!full && SkyLogNow() < end) {
        int in = -1;
        pid_t pid = SkyLogcatStart(&in, seen);
        if (pid > 0) {
            char buf[16384];
            long synced = SkyLogNow();
            while (!full && SkyLogNow() < end) {
                pollfd p = {in, POLLIN, 0};
                int r = poll(&p, 1, 1000);
                if (r < 0 && errno != EINTR) break;
                if (r > 0) {
                    ssize_t n = read(in, buf, sizeof(buf));
                    if (n <= 0) break;  // logcat ended
                    seen = seen || memmem(buf, n, "--------- beginning of", 22);
                    full = total + n > kSkyLogMax || write(out, buf, n) != n;
                    total += n;
                }
                if (SkyLogNow() != synced) {
                    fdatasync(out);
                    synced = SkyLogNow();
                }
            }
            kill(pid, SIGKILL);
            close(in);
            waitpid(pid, nullptr, 0);
        }
        if (!full) usleep(500000);
    }
    fdatasync(out);
    close(out);
}

static void SkyLogRun() {
    int in = open(SKY_LOG_KMSG, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (in < 0) return;
    mkdir(SKY_LOG_DIR "/multiboot", 0700);
    rename(SKY_LOG_FILE, SKY_LOG_PREV);
    int out = open(SKY_LOG_FILE, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (out < 0) return;
    pid_t logcat = fork();
    if (logcat == 0) {
        close(in);
        close(out);
        SkyLogcat(SKY_LOG_SECONDS);
        _exit(0);
    }
    SkyLogCopy(in, out, SKY_LOG_ROUNDS);
    close(out);
    close(in);
    if (logcat > 0) waitpid(logcat, nullptr, 0);  // it still uses cust
}

// Find the partition named cust in sysfs.
static bool SkyFindCust(int* major_no, int* minor_no) {
    DIR* dir = opendir(SKY_LOG_SYS);
    if (!dir) return false;
    bool found = false;
    while (dirent* e = readdir(dir)) {
        char path[512], text[1024];
        snprintf(path, sizeof(path), SKY_LOG_SYS "/%s/uevent", e->d_name);
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd < 0) continue;
        ssize_t n = read(fd, text + 1, sizeof(text) - 2);
        close(fd);
        if (n <= 0) continue;
        text[0] = '\n';  // so every key can be matched at the start of a line
        text[n + 1] = 0;
        const char* a = strstr(text, "\nMAJOR=");
        const char* b = strstr(text, "\nMINOR=");
        if (a && b && strstr(text, "\nPARTNAME=cust\n") && sscanf(a + 7, "%d", major_no) == 1 &&
            sscanf(b + 7, "%d", minor_no) == 1) {
            found = true;
            break;
        }
    }
    closedir(dir);
    return found;
}

// Just before the ROM's own init loads the SELinux policy: lay our copy over the file it will read. That file may be in a
// read-only erofs odm, so nothing in it is changed. Any problem: the ROM boots with its own policy.
static void SkyUsePolicy() {
    if (access(SKY_LOG_POLICY, R_OK) != 0) return;
    // the same order as in AOSP's FindPrecompiledSplitPolicy
    for (const char* file : {"/odm/etc/selinux/precompiled_sepolicy", "/vendor/etc/selinux/precompiled_sepolicy"}) {
        if (access(file, R_OK) != 0) continue;
        if (mount(SKY_LOG_POLICY, file, nullptr, MS_BIND, nullptr) != 0) PLOG(ERROR) << "sky: log: policy not used";
        else LOG(ERROR) << "sky: log: policy laid over " << file;
        return;
    }
}

// Call once /dev, /sys and /dev/kmsg exist. The child waits for the storage driver by itself, so
// the log also holds what happens while init loads modules and makes its devices.
static void SkyStartLog() {
    // Without this the kernel drops init's messages after 10, so "Loading module" lines go missing.
    int km = open(SKY_LOG_DEVKMSG, O_WRONLY | O_CLOEXEC);
    if (km < 0 || write(km, "on\n", 3) != 3) PLOG(ERROR) << "sky: log: rate limit stays on";
    if (km >= 0) close(km);
    pid_t pid = fork();
    if (pid != 0) {
        if (pid < 0) PLOG(ERROR) << "sky: log: fork failed";
        return;
    }
    // Child: drop init's "reboot on crash" handlers.
    for (int sig : {SIGABRT, SIGBUS, SIGFPE, SIGILL, SIGSEGV, SIGSYS, SIGTRAP}) signal(sig, SIG_DFL);
    // Private mounts, so cust is invisible to init and to the test ROM.
    if (unshare(CLONE_NEWNS) != 0 || mount(nullptr, "/", nullptr, MS_REC | MS_PRIVATE, nullptr) != 0 ||
        (mkdir(SKY_LOG_DIR, 0700) != 0 && errno != EEXIST)) {
        PLOG(ERROR) << "sky: log: cannot prepare";
        _exit(0);
    }
    int major_no = 0, minor_no = 0;
    bool found = false;
    for (int i = 0; i < kSkyLogWait && !(found = SkyFindCust(&major_no, &minor_no)); i++) usleep(100000);
    if (!found || (mknod(SKY_LOG_NODE, S_IFBLK | 0600, makedev(major_no, minor_no)) != 0 && errno != EEXIST) ||
        mount(SKY_LOG_NODE, SKY_LOG_DIR, "ext4", MS_NOSUID | MS_NODEV | MS_NOEXEC, "") != 0) {
        PLOG(ERROR) << "sky: log: cannot mount cust";
        _exit(0);
    }
    SkyLogRun();
    umount(SKY_LOG_DIR);
    _exit(0);
}
