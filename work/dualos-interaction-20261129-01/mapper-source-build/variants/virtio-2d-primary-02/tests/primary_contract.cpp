// Host-only selection contract. The implementation under test is the complete
// real gbm_mesa_internals.cpp. Only DRM/device/filesystem boundaries are fake.
#include <cassert>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <utility>
#include <map>
#include <string>
#include <vector>
#include <fcntl.h>
#include <unistd.h>
#include <glob.h>
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <virtgpu_drm.h>

struct Fd { std::string path; bool master; };
static std::map<int, Fd> fds;
static int next_fd = 100, query_count, lookup_count, drops, creates, scans, version_calls;
static std::string gpu_name = "virtio_gpu", created_path;
static bool query_error, query_no_write, lookup_error, open_error, drop_error;
static bool primary_master = true, created_master, version_error;
static int features = 0;
static int query_fd = -1, lookup_fd = -1;
static std::vector<std::string> opened;
static int fake_open(const char *path, int flags, ...) {
    if ((flags & O_CLOEXEC) == 0 || (flags & O_RDWR) == 0) std::abort();
    opened.emplace_back(path);
    if (open_error && !strcmp(path, "/dev/dri/card7")) { errno = EACCES; return -1; }
    int fd = next_fd++;
    fds[fd] = {path, primary_master && std::string(path).find("/card") != std::string::npos};
    return fd;
}
static int fake_close(int fd) {
    if (!fds.erase(fd)) { errno = EBADF; return -1; }
    return 0;
}
static int fake_dup(int fd) {
    if (!fds.count(fd)) { errno = EBADF; return -1; }
    int n = next_fd++; fds[n] = fds[fd]; return n;
}
static int fake_glob(const char *pattern, int, int (*)(const char *, int), glob_t *g) {
    ++scans;
    bool render = std::string(pattern).find("renderD") != std::string::npos;
    g->gl_pathc = render ? 1 : 2;
    g->gl_pathv = static_cast<char **>(calloc(g->gl_pathc+1, sizeof(char *)));
    g->gl_pathv[0] = strdup(render ? "/dev/dri/renderD128" : "/dev/dri/card0");
    if (!render) g->gl_pathv[1] = strdup("/dev/dri/card7");
    return 0;
}
static void fake_globfree(glob_t *g) {
    for (size_t i = 0; i < g->gl_pathc; ++i) free(g->gl_pathv[i]);
    free(g->gl_pathv);
}
static drmVersionPtr fake_version(int fd) {
    ++version_calls;
    if (!fds.count(fd) || (version_error && version_calls > 1)) return nullptr;
    auto v = static_cast<drmVersionPtr>(calloc(1, sizeof(drmVersion)));
    v->name = strdup(gpu_name.c_str()); v->name_len = gpu_name.size(); return v;
}
static void fake_free_version(drmVersionPtr v) { free(v->name); free(v); }
static drmModeResPtr fake_resources(int fd) {
    if (fds.at(fd).path.find("renderD") != std::string::npos) return nullptr;
    auto r = static_cast<drmModeResPtr>(calloc(1, sizeof(drmModeRes)));
    r->count_crtcs = r->count_connectors = r->count_encoders = 1; return r;
}
static void fake_free_resources(drmModeResPtr r) { free(r); }
static int fake_ioctl(int fd, unsigned long request, void *ptr) {
    ++query_count; query_fd = fd;
    if (request != DRM_IOCTL_VIRTGPU_GETPARAM) std::abort();
    auto p = static_cast<drm_virtgpu_getparam *>(ptr);
    if (p->param != VIRTGPU_PARAM_3D_FEATURES) std::abort();
    if (query_error) { errno = EINVAL; return -1; }
    if (!query_no_write) *reinterpret_cast<int *>(p->value) = features;
    return 0;
}
static char *fake_primary(int fd) {
    ++lookup_count; lookup_fd = fd;
    if (lookup_error) { errno = ENODEV; return nullptr; }
    // Intentionally NOT card0: only the primary paired to this render node.
    return strdup("/dev/dri/card7");
}
static int fake_is_master(int fd) { return fds.at(fd).master; }
static int fake_drop_master(int fd) {
    ++drops;
    if (drop_error) { errno = EPERM; return -1; }
    fds.at(fd).master = false; return 0;
}
#define open fake_open
#define close fake_close
#define dup fake_dup
#define glob fake_glob
#define globfree fake_globfree
#define drmGetVersion fake_version
#define drmFreeVersion fake_free_version
#define drmModeGetResources fake_resources
#define drmModeFreeResources fake_free_resources
#define drmIoctl fake_ioctl
#define drmGetPrimaryDeviceNameFromFd fake_primary
#define drmIsMaster fake_is_master
#define drmDropMaster fake_drop_master
#define EMBEDDED_GBM_WRAPPER
#include "gbm_mesa_driver/gbm_mesa_internals.cpp"
#undef open
#undef close
#undef dup
#undef glob
#undef globfree
#undef drmGetVersion
#undef drmFreeVersion
#undef drmModeGetResources
#undef drmModeFreeResources
#undef drmIoctl
#undef drmGetPrimaryDeviceNameFromFd
#undef drmIsMaster
#undef drmDropMaster

extern "C" void drv_log_prefix(enum drv_log_level, const char *, const char *, int, const char *, ...) {}
static gbm_device *create_device(int fd) {
    ++creates; created_path = fds.at(fd).path; created_master = fds.at(fd).master;
    return reinterpret_cast<gbm_device *>(uintptr_t(1));
}
static void destroy_device(gbm_device *) {}
extern "C" gbm_ops *get_gbm_ops() {
    static gbm_ops ops{};
    ops.dev_create = create_device; ops.dev_destroy = destroy_device; return &ops;
}
#define CHECK(x) do { if (!(x)) { \
    std::fprintf(stderr, "FAIL line %d: %s; created=%s query=%d lookup=%d drops=%d\n", \
                 __LINE__, #x, created_path.c_str(), query_count, lookup_count, drops); return 1; } } while (0)

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    std::string test = argv[1];
    bool mapper = test.find("mapper") != std::string::npos;
    bool expect_primary = true, expect_failure = false;
    if (test.find("virgl") != std::string::npos) { features = 1; expect_primary = false; }
    if (test.find("query_failure") != std::string::npos) { query_error = true; expect_primary = false; }
    if (test == "query_no_write") { query_no_write = true; expect_primary = false; }
    if (test == "other_gpu") { gpu_name = "msm"; expect_primary = false; }
    if (test.find("separate_dc") != std::string::npos) { gpu_name = "panfrost"; expect_primary = false; }
    if (test == "version_failure") { version_error = true; expect_primary = false; }
    if (test == "already_not_master") primary_master = false;
    if (test == "primary_lookup_failure") { lookup_error = true; expect_failure = true; }
    if (test == "primary_open_failure") { open_error = true; expect_failure = true; }
    if (test == "drop_master_failure") { drop_error = true; expect_failure = true; }
    driver d{};
    auto result = gbm_mesa_get_or_init_driver(&d, mapper);
    if (expect_failure) {
        CHECK(!result && !d.priv && creates == 0);
        CHECK(lookup_count == 1 && scans == 1);
    } else {
        CHECK(result && d.priv && creates == 1);
        if (expect_primary) {
            CHECK(created_path == "/dev/dri/card7" && !created_master);
            CHECK(query_count == 1 && lookup_count == 1 && query_fd == lookup_fd);
            CHECK(drops == (primary_master ? 1 : 0) && scans == 1);
        } else {
            std::string expected = test == "separate_dc_allocator" ? "/dev/dri/card0" : "/dev/dri/renderD128";
            CHECK(created_path == expected && !created_master);
            CHECK(lookup_count == 0);
            if (test == "other_gpu" || test.find("separate_dc") != std::string::npos || test == "version_failure")
                CHECK(query_count == 0);
        }
        // Mapper and allocator share the cached driver without reopening nodes.
        int prior_scans = scans, prior_query = query_count;
        CHECK(gbm_mesa_get_or_init_driver(&d, !mapper) == result);
        CHECK(scans == prior_scans && query_count == prior_query && creates == 1);
    }
    gbm_mesa_driver_close(&d); result.reset();
    CHECK(fds.empty());
    std::printf("PASS %s\n", test.c_str());
    return 0;
}
