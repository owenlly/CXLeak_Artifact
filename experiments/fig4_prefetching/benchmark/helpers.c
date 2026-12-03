#define _GNU_SOURCE

#include "bandwidth-latency.h"

#include <errno.h>
#include <ctype.h>
#include <limits.h>
#include <numa.h>
#include <numaif.h>
#include <sys/mman.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

uint64_t rdtscp(void)
{
    uint32_t lo, hi;
    asm volatile(
        "rdtscp\n\t"
        "lfence\n\t"
        : "=a"(lo), "=d"(hi)
        :
        : "%rcx");
    return ((uint64_t)hi << 32) | lo;
}

void mfence(void)
{
    asm volatile("mfence" ::: "memory");
}

void clflush(const void *addr)
{
    asm volatile("clflushopt (%0)" ::"r"(addr) : "memory");
}

void clwb(const void *addr)
{
    asm volatile("clwb (%0)" ::"r"(addr) : "memory");
}

uint64_t gettime_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

void sfence(void)
{
    asm volatile("sfence" ::: "memory");
}

void msleep(unsigned int ms)
{
    if (ms == 0)
        return;

    struct timespec req;
    req.tv_sec = ms / 1000U;
    req.tv_nsec = (long)(ms % 1000U) * 1000000L;

    while (nanosleep(&req, &req) != 0) {
        if (errno != EINTR)
            break;
    }
}

static uint64_t xorshift64star(uint64_t *state)
{
    uint64_t x = *state;
    x ^= x >> 12;
    x ^= x << 25;
    x ^= x >> 27;
    *state = x;
    return x * 0x2545F4914F6CDD1DULL;
}

int build_chasing_index(uint64_t *idx, uint64_t count, int pattern)
{
    uint64_t i;

    if (count == 0)
        return -1;

    if (pattern == ACCESS_SEQUENTIAL) {
        for (i = 0; i < count - 1; i++)
            idx[i] = i + 1;
        idx[count - 1] = 0;
    } else {
        uint64_t *perm = malloc(sizeof(uint64_t) * count);
        if (!perm)
            return -1;
        for (i = 0; i < count; i++)
            perm[i] = i;

        uint64_t rng_state = 0xdeadbeefcafe1234ULL ^ (uint64_t)time(NULL);
        for (i = count - 1; i > 0; i--) {
            uint64_t j = xorshift64star(&rng_state) % (i + 1);
            uint64_t tmp = perm[i];
            perm[i] = perm[j];
            perm[j] = tmp;
        }
        for (i = 0; i < count - 1; i++)
            idx[perm[i]] = perm[i + 1];
        idx[perm[count - 1]] = perm[0];
        free(perm);
    }
    return 0;
}

int pin_to_core(int core_id)
{
    cpu_set_t cpuset;
    if (core_id < 0 || core_id >= CPU_SETSIZE)
        return EINVAL;
    CPU_ZERO(&cpuset);
    CPU_SET(core_id, &cpuset);
    return pthread_setaffinity_np(pthread_self(), sizeof(cpuset), &cpuset);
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

const char *access_pattern_to_str(int pattern)
{
    switch (pattern) {
    case ACCESS_SEQUENTIAL:
        return "sequential";
    case ACCESS_RANDOM:
        return "random";
    case ACCESS_CHASE:
        return "chase";
    default:
        return "unknown";
    }
}

void usage(const char *prog)
{
    fprintf(stderr,
        "Usage: %s [options]\n"
        "\n"
        "  -b, --bw-threads <N>        Number of bandwidth threads (used only when -B is not given, default: %d)\n"
        "  -l, --lat-core <id>         Core ID for latency thread (default: %d)\n"
        "  -B, --bw-cores <list>       Core IDs/ranges for bandwidth threads, e.g. 1,2,4-8\n"
        "                               (default: latency_core+1, +2, ...)\n"
        "  -n, --lat-node <id>         NUMA node for latency buffer (default: %d)\n"
        "  -N, --bw-node <id>          NUMA node for bandwidth buffers (default: %d)\n"
        "  -s, --lat-stride <bytes>    Stride for latency thread (default: %d)\n"
        "  -S, --bw-stride <bytes>     Stride for bandwidth threads (default: %d)\n"
        "  -x, --lat-msleep <ms>       Sleep after each latency loop in ms (default: %d)\n"
        "  -X, --bw-msleep <ms>        Sleep after each bandwidth loop in ms (default: %d)\n"
        "  -c, --lat-mem-channel <0|1> Latency thread memory channel select via base offset\n"
        "                               (effective only when lat-stride >= 128, default: %d)\n"
        "  -C, --bw-mem-channel <0|1>  Bandwidth thread memory channel select via base offset\n"
        "                               (effective only when bw-stride >= 128, default: %d)\n"
        "  -p, --lat-pattern <pat>     Latency access pattern: seq|rand (default: seq)\n"
        "  -P, --bw-pattern <pat>      Bandwidth access pattern: seq|rand|chase (default: seq)\n"
        "                               chase is read-only and creates dependent pointer chasing traffic\n"
        "  -r, --lat-rw <mode>         Latency R/W mode: read|write|readwrite|ntwrite|readntwrite (default: read)\n"
        "  -R, --bw-rw <mode>          Bandwidth R/W mode: read|write|readwrite|ntwrite|readntwrite|clflush|clwb (default: read)\n"
        "      --bw-seq-unroll <N>     Manually unrolled seq read/write/ntwrite ops: 1|2|4|8|16|32|64 (default: %d)\n"
        "      --bw-chase-lanes <N>    Manually unrolled pointer-chase lanes: 1|2|4|8|16 (default: %d)\n"
        "  -q, --lat-percentiles       Enable latency p90/p95/p99 collection (default: disabled)\n"
        "  -t, --duration <sec>        Test duration in seconds (default: %d)\n"
        "  -m, --buf-size <MB>         Buffer size per thread in MB (default: %d)\n"
        "  -h, --help                  Show this help\n"
        "\n"
        "Example:\n"
        "  %s -b 4 -l 0 -B 1,2,3,4 -n 2 -N 2 -s 128 -S 64 -x 0 -X 0 -c 1 -C 0 -p seq -P seq -r read -R write -t 10 -m 256\n"
        "\n",
        prog,
        DEFAULT_BW_THREADS,
        DEFAULT_LAT_CORE,
        DEFAULT_LAT_NODE,
        DEFAULT_BW_NODE,
        DEFAULT_LAT_STRIDE,
        DEFAULT_BW_STRIDE,
        DEFAULT_LAT_SLEEP_MS,
        DEFAULT_BW_SLEEP_MS,
        DEFAULT_MEM_CHANNEL,
        DEFAULT_MEM_CHANNEL,
        DEFAULT_BW_SEQ_UNROLL,
        DEFAULT_BW_CHASE_LANES,
        DEFAULT_DURATION_S,
        DEFAULT_BUF_SIZE_MB,
        prog);
}
