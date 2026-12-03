#define _GNU_SOURCE

#include "cxl_io_helpers.h"

#include <ctype.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <numa.h>
#include <numaif.h>
#include <sys/mman.h>
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <string.h>

static uint64_t xorshift64star(uint64_t *state)
{
    uint64_t x = *state;

    x ^= x >> 12;
    x ^= x << 25;
    x ^= x >> 27;
    *state = x;
    return x * 0x2545F4914F6CDD1DULL;
}

static const char *lat_mode_to_str(lat_mode_t mode)
{
    return mode == LAT_MODE_CFG ? "cfg" : "bar";
}

void usage(FILE *stream, const char *prog)
{
    fprintf(stream, "Usage:\n");
    fprintf(stream, "  %s --bdf <domain:bus:dev.fn> --cfg-latency <offset> <width> [options]\n", prog);
    fprintf(stream, "  %s --bdf <domain:bus:dev.fn> --bar-latency <bar> <offset> <width> [options]\n", prog);
    fprintf(stream, "\n");
    fprintf(stream, "Common options:\n");
    fprintf(stream, "  --bdf <domain:bus:dev.fn>    default: %s\n", DEFAULT_BDF);
    fprintf(stream, "  --lat-core <id>              default: %d\n", DEFAULT_LAT_CORE);
    fprintf(stream, "  --duration <sec>             shorthand for both latency and bandwidth duration\n");
    fprintf(stream, "  --lat-duration <sec>         default: %d\n", DEFAULT_LAT_DURATION_S);
    fprintf(stream, "  --bw-duration <sec>          default: %d\n", DEFAULT_BW_DURATION_S);
    fprintf(stream, "\n");
    fprintf(stream, "Bandwidth-thread options:\n");
    fprintf(stream, "  --bw-cores <list>            e.g. 1,2,3,4 or 1-4; omit for no pressure\n");
    fprintf(stream, "  --bw-node <id>               default: %d\n", DEFAULT_BW_NODE);
    fprintf(stream, "  --bw-stride <bytes>          default: %d\n", DEFAULT_BW_STRIDE);
    fprintf(stream, "  --bw-pattern <seq|rand>      default: seq\n");
    fprintf(stream, "  --bw-rw <mode>               read|write|readwrite|ntwrite|readntwrite|clflush|clwb\n");
    fprintf(stream, "  --bw-msleep <ms>             default: %d\n", DEFAULT_BW_SLEEP_MS);
    fprintf(stream, "  --bw-mem-channel <0|1>       default: %d\n", DEFAULT_BW_MEM_CHANNEL);
    fprintf(stream, "  --buf-size <MB>              default: %" PRIu64 "\n",
            (uint64_t)DEFAULT_BUF_SIZE_MB);
    fprintf(stream, "\n");
    fprintf(stream, "Examples:\n");
    fprintf(stream, "  %s --bdf 0000:16:00.0 --cfg-latency 0x10 4 --lat-core 0 --lat-duration 5\n", prog);
    fprintf(stream,
            "  %s --bdf 0000:16:00.0 --bar-latency 0 0x0 4 "
            "--lat-core 0 --lat-duration 5 --bw-duration 5 --bw-cores 1,2,3,4 "
            "--bw-node 2 --bw-stride 128 --bw-pattern seq --bw-rw read\n",
            prog);
}

int parse_u64(const char *s, uint64_t *out)
{
    char *end = NULL;
    unsigned long long value;

    if (s == NULL || *s == '-' || isspace((unsigned char)*s)) return -1;
    errno = 0;
    value = strtoull(s, &end, 0);
    if (errno != 0 || end == s || *end != '\0') {
        return -1;
    }

    *out = (uint64_t)value;
    return 0;
}

int parse_width(const char *s, size_t *width)
{
    uint64_t value;

    if (parse_u64(s, &value) != 0) {
        return -1;
    }
    if (value != 1 && value != 2 && value != 4 && value != 8) {
        return -1;
    }

    *width = (size_t)value;
    return 0;
}

int parse_pattern(const char *s, int *pattern)
{
    if (strcmp(s, "rand") == 0 || strcmp(s, "random") == 0) {
        *pattern = ACCESS_RANDOM;
    } else if (strcmp(s, "seq") == 0 || strcmp(s, "sequential") == 0) {
        *pattern = ACCESS_SEQUENTIAL;
    } else {
        return -1;
    }

    return 0;
}

int parse_rw_mode(const char *s, int *rw_mode)
{
    if (strcmp(s, "read") == 0) {
        *rw_mode = RW_READ;
    } else if (strcmp(s, "write") == 0) {
        *rw_mode = RW_WRITE;
    } else if (strcmp(s, "readwrite") == 0 || strcmp(s, "rw") == 0) {
        *rw_mode = RW_READWRITE;
    } else if (strcmp(s, "ntwrite") == 0 || strcmp(s, "ntw") == 0) {
        *rw_mode = RW_NTWRITE;
    } else if (strcmp(s, "readntwrite") == 0 || strcmp(s, "rntw") == 0) {
        *rw_mode = RW_READNTWRITE;
    } else if (strcmp(s, "clflush") == 0 || strcmp(s, "clf") == 0 || strcmp(s, "flush") == 0) {
        *rw_mode = RW_CLFLUSH;
    } else if (strcmp(s, "clwb") == 0 || strcmp(s, "cwb") == 0 || strcmp(s, "writeback") == 0) {
        *rw_mode = RW_CLWB;
    } else {
        return -1;
    }

    return 0;
}

int parse_int_list(const char *str, int *out, int max_count)
{
    int n = 0;
    if (!str || !*str || *str == ',' || str[strlen(str) - 1] == ',' ||
        strstr(str, ",,"))
        return -1;
    char *dup = strdup(str);
    if (!dup)
        return -1;

    char *tok = strtok(dup, ",");
    while (tok) {
        while (isspace((unsigned char)*tok))
            tok++;
        if (*tok == '\0') {
            free(dup);
            return -1;
        }

        char *dash = strchr(tok, '-');
        if (!dash) {
            char *endp = NULL;
            errno = 0;
            long v = strtol(tok, &endp, 10);
            while (endp && isspace((unsigned char)*endp))
                endp++;
            if (errno == ERANGE || endp == tok || !endp || *endp != '\0' || v < INT_MIN || v > INT_MAX || n >= max_count) {
                free(dup);
                return -1;
            }
            out[n++] = (int)v;
        } else {
            *dash = '\0';
            char *lo_s = tok;
            char *hi_s = dash + 1;

            char *p = lo_s + strlen(lo_s);
            while (p > lo_s && isspace((unsigned char)p[-1])) {
                p--;
                *p = '\0';
            }
            p = hi_s + strlen(hi_s);
            while (p > hi_s && isspace((unsigned char)p[-1])) {
                p--;
                *p = '\0';
            }
            while (isspace((unsigned char)*lo_s))
                lo_s++;
            while (isspace((unsigned char)*hi_s))
                hi_s++;

            if (*lo_s == '\0' || *hi_s == '\0') {
                free(dup);
                return -1;
            }

            char *end_lo = NULL;
            char *end_hi = NULL;
            long lo = strtol(lo_s, &end_lo, 10);
            long hi = strtol(hi_s, &end_hi, 10);
            if (!end_lo || !end_hi || *end_lo != '\0' || *end_hi != '\0' ||
                lo < INT_MIN || lo > INT_MAX || hi < INT_MIN || hi > INT_MAX) {
                free(dup);
                return -1;
            }

            int step = (lo <= hi) ? 1 : -1;
            for (long v = lo;; v += step) {
                if (n >= max_count) {
                    free(dup);
                    return -1;
                }
                out[n++] = (int)v;
                if (v == hi)
                    break;
            }
        }
        tok = strtok(NULL, ",");
    }

    free(dup);
    return n;
}

static int parse_nonnegative_int(const char *s, int *out)
{
    uint64_t value;
    if (parse_u64(s, &value) != 0 || value > INT_MAX) return -1;
    *out = (int)value;
    return 0;
}

int parse_args(int argc, char **argv, options_t *opts)
{
    int i;
    int lat_duration_explicit = 0;
    int bw_duration_explicit = 0;

    memset(opts, 0, sizeof(*opts));
    opts->bdf = DEFAULT_BDF;
    opts->lat_core = DEFAULT_LAT_CORE;
    opts->lat_duration_s = DEFAULT_LAT_DURATION_S;
    opts->bw_duration_s = DEFAULT_BW_DURATION_S;
    opts->bw_node = DEFAULT_BW_NODE;
    opts->bw_stride = DEFAULT_BW_STRIDE;
    opts->bw_pattern = ACCESS_SEQUENTIAL;
    opts->bw_rw = RW_READ;
    opts->bw_sleep_ms = DEFAULT_BW_SLEEP_MS;
    opts->bw_mem_channel = DEFAULT_BW_MEM_CHANNEL;
    opts->buf_size_mb = DEFAULT_BUF_SIZE_MB;

    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--bdf") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--bdf requires an argument\n");
                return -1;
            }
            opts->bdf = argv[++i];
        } else if (strcmp(argv[i], "--cfg-latency") == 0) {
            uint64_t offset;

            if (i + 2 >= argc || opts->lat_mode != LAT_MODE_NONE) {
                fprintf(stderr, "--cfg-latency requires <offset> <width> and must be unique\n");
                return -1;
            }
            if (parse_u64(argv[++i], &offset) != 0 || parse_width(argv[++i], &opts->cfg_width) != 0) {
                fprintf(stderr, "invalid --cfg-latency arguments\n");
                return -1;
            }
            opts->lat_mode = LAT_MODE_CFG;
            opts->cfg_offset = (off_t)offset;
        } else if (strcmp(argv[i], "--bar-latency") == 0) {
            uint64_t bar_index;
            uint64_t offset;

            if (i + 3 >= argc || opts->lat_mode != LAT_MODE_NONE) {
                fprintf(stderr, "--bar-latency requires <bar> <offset> <width> and must be unique\n");
                return -1;
            }
            if (parse_u64(argv[++i], &bar_index) != 0 ||
                parse_u64(argv[++i], &offset) != 0 ||
                parse_width(argv[++i], &opts->bar_width) != 0) {
                fprintf(stderr, "invalid --bar-latency arguments\n");
                return -1;
            }
            if (bar_index > 5) {
                fprintf(stderr, "BAR index must be 0..5\n");
                return -1;
            }
            opts->lat_mode = LAT_MODE_BAR;
            opts->bar_index = (unsigned int)bar_index;
            opts->bar_offset = (off_t)offset;
        } else if (strcmp(argv[i], "--lat-core") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--lat-core requires an argument\n");
                return -1;
            }
            if (parse_nonnegative_int(argv[++i], &opts->lat_core) != 0) return -1;
        } else if (strcmp(argv[i], "--duration") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--duration requires an argument\n");
                return -1;
            }
            if (parse_nonnegative_int(argv[++i], &opts->lat_duration_s) != 0) return -1;
            opts->bw_duration_s = opts->lat_duration_s;
            lat_duration_explicit = 1;
            bw_duration_explicit = 1;
        } else if (strcmp(argv[i], "--lat-duration") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--lat-duration requires an argument\n");
                return -1;
            }
            if (parse_nonnegative_int(argv[++i], &opts->lat_duration_s) != 0) return -1;
            lat_duration_explicit = 1;
        } else if (strcmp(argv[i], "--bw-duration") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--bw-duration requires an argument\n");
                return -1;
            }
            if (parse_nonnegative_int(argv[++i], &opts->bw_duration_s) != 0) return -1;
            bw_duration_explicit = 1;
        } else if (strcmp(argv[i], "--bw-cores") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--bw-cores requires a list\n");
                return -1;
            }
            opts->bw_threads_num = parse_int_list(argv[++i], opts->bw_cores, MAX_BW_THREADS);
            if (opts->bw_threads_num <= 0) {
                fprintf(stderr, "invalid --bw-cores list\n");
                return -1;
            }
        } else if (strcmp(argv[i], "--bw-node") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--bw-node requires an argument\n");
                return -1;
            }
            if (parse_nonnegative_int(argv[++i], &opts->bw_node) != 0) return -1;
        } else if (strcmp(argv[i], "--bw-stride") == 0) {
            uint64_t stride;

            if (i + 1 >= argc || parse_u64(argv[++i], &stride) != 0) {
                fprintf(stderr, "invalid --bw-stride\n");
                return -1;
            }
            opts->bw_stride = stride;
        } else if (strcmp(argv[i], "--bw-pattern") == 0) {
            if (i + 1 >= argc || parse_pattern(argv[++i], &opts->bw_pattern) != 0) {
                fprintf(stderr, "invalid --bw-pattern\n");
                return -1;
            }
        } else if (strcmp(argv[i], "--bw-rw") == 0) {
            if (i + 1 >= argc || parse_rw_mode(argv[++i], &opts->bw_rw) != 0) {
                fprintf(stderr, "invalid --bw-rw\n");
                return -1;
            }
        } else if (strcmp(argv[i], "--bw-msleep") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--bw-msleep requires an argument\n");
                return -1;
            }
            if (parse_nonnegative_int(argv[++i], &opts->bw_sleep_ms) != 0) return -1;
        } else if (strcmp(argv[i], "--bw-mem-channel") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--bw-mem-channel requires an argument\n");
                return -1;
            }
            if (parse_nonnegative_int(argv[++i], &opts->bw_mem_channel) != 0) return -1;
        } else if (strcmp(argv[i], "--buf-size") == 0) {
            uint64_t buf_size_mb;

            if (i + 1 >= argc || parse_u64(argv[++i], &buf_size_mb) != 0 || buf_size_mb == 0) {
                fprintf(stderr, "invalid --buf-size\n");
                return -1;
            }
            opts->buf_size_mb = buf_size_mb;
        } else if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
            usage(stdout, argv[0]);
            exit(0);
        } else {
            fprintf(stderr, "unknown argument: %s\n", argv[i]);
            return -1;
        }
    }

    if (bw_duration_explicit && !lat_duration_explicit) {
        opts->lat_duration_s = opts->bw_duration_s / 2;
        if (opts->lat_duration_s <= 0) {
            opts->lat_duration_s = 1;
        }
    }

    if (opts->lat_mode == LAT_MODE_NONE) {
        fprintf(stderr, "select one latency mode: --cfg-latency or --bar-latency\n");
        return -1;
    }
    if (opts->lat_duration_s < 0) {
        fprintf(stderr, "lat-duration must be >= 0\n");
        return -1;
    }
    if (opts->bw_duration_s < 0) {
        fprintf(stderr, "bw-duration must be >= 0\n");
        return -1;
    }
    if (opts->bw_stride < DEFAULT_BLOCK_SIZE) {
        fprintf(stderr, "bw-stride must be >= %d bytes\n", DEFAULT_BLOCK_SIZE);
        return -1;
    }
    if (opts->bw_mem_channel != 0 && opts->bw_mem_channel != 1) {
        fprintf(stderr, "bw-mem-channel must be 0 or 1\n");
        return -1;
    }
    if (opts->bw_sleep_ms < 0) {
        fprintf(stderr, "bw-msleep must be >= 0\n");
        return -1;
    }

    if (opts->lat_core < 0 || opts->lat_core >= CPU_SETSIZE ||
        opts->buf_size_mb > (SIZE_MAX >> 20) ||
        opts->bw_stride > (opts->buf_size_mb << 20) ||
        opts->bar_offset < 0 || opts->cfg_offset < 0 ||
        (opts->lat_mode == LAT_MODE_BAR &&
         ((uint64_t)opts->bar_offset > (uint64_t)INT64_MAX - opts->bar_width ||
          opts->bar_offset % (off_t)opts->bar_width != 0))) {
        fprintf(stderr, "invalid CPU, buffer size, or BAR offset\n");
        return -1;
    }
    for (i = 0; i < opts->bw_threads_num; i++) {
        if (opts->bw_cores[i] < 0 || opts->bw_cores[i] >= CPU_SETSIZE ||
            opts->bw_cores[i] == opts->lat_core) {
            fprintf(stderr, "invalid or overlapping bandwidth CPU\n");
            return -1;
        }
        for (int j = 0; j < i; j++) {
            if (opts->bw_cores[i] == opts->bw_cores[j]) {
                fprintf(stderr, "duplicate bandwidth CPU\n");
                return -1;
            }
        }
    }
    return 0;
}

int open_checked(const char *path, int flags)
{
    int fd;

    fd = open(path, flags);
    if (fd < 0) {
        fprintf(stderr, "open %s failed: %s\n", path, strerror(errno));
        return -1;
    }
    return fd;
}

int pread_exact(int fd, void *buf, size_t count, off_t offset, const char *what)
{
    ssize_t got;

    got = pread(fd, buf, count, offset);
    if (got < 0) {
        fprintf(stderr, "%s failed at offset 0x%jx: %s\n",
                what, (uintmax_t)offset, strerror(errno));
        return -1;
    }
    if ((size_t)got != count) {
        fprintf(stderr, "%s short read at offset 0x%jx: expected %zu got %zd\n",
                what, (uintmax_t)offset, count, got);
        return -1;
    }

    return 0;
}

int build_config_path(char *buf, size_t buf_len, const char *bdf)
{
    int ret;

    ret = snprintf(buf, buf_len, "%s/%s/config", SYSFS_PCI_DEVICES, bdf);
    if (ret < 0 || (size_t)ret >= buf_len) {
        return -1;
    }
    return 0;
}

int build_resource_path(char *buf, size_t buf_len, const char *bdf, unsigned int bar_index)
{
    int ret;

    ret = snprintf(buf, buf_len, "%s/%s/resource%u", SYSFS_PCI_DEVICES, bdf, bar_index);
    if (ret < 0 || (size_t)ret >= buf_len) {
        return -1;
    }
    return 0;
}

int build_chasing_index(uint64_t *idx, uint64_t count, int pattern)
{
    uint64_t i;

    if (count == 0) {
        return -1;
    }

    if (pattern == ACCESS_SEQUENTIAL) {
        for (i = 0; i < count - 1; i++) {
            idx[i] = i + 1;
        }
        idx[count - 1] = 0;
    } else {
        uint64_t *perm;
        uint64_t rng_state;

        perm = malloc(sizeof(uint64_t) * count);
        if (perm == NULL) {
            return -1;
        }
        for (i = 0; i < count; i++) {
            perm[i] = i;
        }

        rng_state = 0xdeadbeefcafe1234ULL ^ (uint64_t)time(NULL);
        for (i = count - 1; i > 0; i--) {
            uint64_t j = xorshift64star(&rng_state) % (i + 1);
            uint64_t tmp = perm[i];

            perm[i] = perm[j];
            perm[j] = tmp;
        }
        for (i = 0; i < count - 1; i++) {
            idx[perm[i]] = perm[i + 1];
        }
        idx[perm[count - 1]] = perm[0];
        free(perm);
    }

    return 0;
}

int pin_to_core(int core_id)
{
    cpu_set_t cpuset;

    if (core_id < 0 || core_id >= CPU_SETSIZE) { errno = EINVAL; return -1; }
    CPU_ZERO(&cpuset);
    CPU_SET(core_id, &cpuset);
    int rc = pthread_setaffinity_np(pthread_self(), sizeof(cpuset), &cpuset);
    if (rc) { errno = rc; return -1; }
    return 0;
}

void *alloc_on_node(size_t size, int node)
{
    struct bitmask *mask = numa_allocate_nodemask();
    if (!mask)
        return NULL;
    if (node < 0 || (unsigned int)node >= mask->size ||
        !numa_bitmask_isbitset(numa_all_nodes_ptr, node)) {
        numa_free_nodemask(mask);
        errno = EINVAL;
        return NULL;
    }
    numa_bitmask_setbit(mask, node);
    void *p = mmap(NULL, size, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED) {
        numa_free_nodemask(mask);
        return NULL;
    }
    if (mbind(p, size, MPOL_BIND, mask->maskp, mask->size, 0) != 0) {
        int error = errno;
        munmap(p, size);
        numa_free_nodemask(mask);
        errno = error;
        return NULL;
    }
    numa_free_nodemask(mask);
    memset(p, 0xAA, size);
    return p;
}

const char *rw_mode_to_str(int rw_mode)
{
    switch (rw_mode) {
    case RW_READ:
        return "read";
    case RW_WRITE:
        return "write";
    case RW_READWRITE:
        return "readwrite";
    case RW_NTWRITE:
        return "ntwrite";
    case RW_READNTWRITE:
        return "readntwrite";
    case RW_CLFLUSH:
        return "clflush";
    case RW_CLWB:
        return "clwb";
    default:
        return "unknown";
    }
}

int print_configuration(const options_t *opts)
{
    int i;

    printf("=== CXL IO + MEM Test Configuration ===\n");
    printf("  Latency mode       : %s\n", lat_mode_to_str(opts->lat_mode));
    if (opts->lat_mode == LAT_MODE_CFG) {
        printf("  Latency target     : cfg[%#jx] (%zuB)\n",
               (uintmax_t)opts->cfg_offset, opts->cfg_width);
    } else {
        printf("  Latency target     : bar%u[%#jx] (%zuB)\n",
               opts->bar_index, (uintmax_t)opts->bar_offset, opts->bar_width);
    }
    printf("  BDF                : %s\n", opts->bdf);
    printf("  Latency core       : %d\n", opts->lat_core);
    printf("  Latency duration   : %d s\n", opts->lat_duration_s);
    printf("  BW duration        : %d s\n", opts->bw_duration_s);
    printf("  Bandwidth cores    : ");
    if (opts->bw_threads_num == 0) {
        printf("(none)\n");
    } else {
        for (i = 0; i < opts->bw_threads_num; i++) {
            printf("%d%s", opts->bw_cores[i], (i < opts->bw_threads_num - 1) ? "," : "");
        }
        printf("\n");
    }
    printf("  Bandwidth node     : %d\n", opts->bw_node);
    printf("  Bandwidth stride   : %" PRIu64 " bytes\n", opts->bw_stride);
    printf("  Bandwidth pattern  : %s\n", opts->bw_pattern == ACCESS_RANDOM ? "random" : "sequential");
    printf("  Bandwidth R/W mode : %s\n", rw_mode_to_str(opts->bw_rw));
    printf("  Bandwidth msleep   : %d ms\n", opts->bw_sleep_ms);
    printf("  Bandwidth channel  : %d (%s)\n",
           opts->bw_mem_channel,
           opts->bw_stride >= 128 ? "active" : "ignored, stride < 128");
    printf("  Buffer size/thread : %" PRIu64 " MB\n", opts->buf_size_mb);
    printf("========================================\n\n");
    return 0;
}
