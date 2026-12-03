#define _GNU_SOURCE

#include "bandwidth-bandwidth.h"

#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <numa.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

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
    if (core_id < 0 || core_id >= CPU_SETSIZE)
        return EINVAL;
    cpu_set_t cpuset;
    CPU_ZERO(&cpuset);
    CPU_SET(core_id, &cpuset);
    return pthread_setaffinity_np(pthread_self(), sizeof(cpuset), &cpuset);
}

int verify_on_node(void *buffer, size_t size, int node, const char *phase)
{
    void *pages[4096];
    int status[4096];
    long page_size = sysconf(_SC_PAGESIZE);
    if (page_size <= 0 || page_size % 128 || (uintptr_t)buffer % page_size) {
        fprintf(stderr, "Error: expected page-aligned buffers with PA6 in the page offset\n");
        return -1;
    }
    size_t count = (size + (size_t)page_size - 1) / (size_t)page_size;
    for (size_t first = 0; first < count; first += 4096) {
        size_t n = count - first < 4096 ? count - first : 4096;
        for (size_t i = 0; i < n; i++)
            pages[i] = (char *)buffer + (first + i) * (size_t)page_size;
        if (numa_move_pages(0, n, pages, NULL, status, 0) != 0) {
            perror("Error: querying NUMA page placement");
            return -1;
        }
        for (size_t i = 0; i < n; i++) {
            if (status[i] != node) {
                fprintf(stderr, "Error: page %zu is on node/status %d; expected node %d\n",
                        first + i, status[i], node);
                return -1;
            }
        }
    }
    printf("PLACEMENT: phase=%s, node=%d, pages=%zu, aligned_128=1\n", phase, node, count);
    return 0;
}

void *alloc_on_node(size_t size, int node)
{
    void *p = numa_alloc_onnode(size, node);
    if (!p)
        return NULL;
    memset(p, 0xAA, size);
    if (verify_on_node(p, size, node, "before") != 0) {
        numa_free(p, size);
        return NULL;
    }
    return p;
}

int parse_int_list(const char *str, int *out, int max_count)
{
    int n = 0;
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
            long v = strtol(tok, &endp, 10);
            while (endp && isspace((unsigned char)*endp))
                endp++;
            if (!endp || *endp != '\0' || v < INT_MIN || v > INT_MAX || n >= max_count) {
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

            {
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

void usage(const char *prog)
{
    fprintf(stderr,
        "Usage: %s [options]\n"
        "\n"
        "Batch 1 options:\n"
        "  --batch1-threads <N>          Number of bandwidth threads in batch1 (default: %d)\n"
        "  --batch1-cores <list>         Core IDs/ranges for batch1, e.g. 0-7 or 0,2,4,6\n"
        "  --batch1-node <id>            NUMA node for batch1 buffers (default: %d)\n"
        "  --batch1-stride <bytes>       Stride for batch1 threads (default: %d)\n"
        "  --batch1-msleep <ms>          Sleep after each batch1 loop (default: %d)\n"
        "  --batch1-mem-channel <0|1>    Channel select for batch1 via base offset (default: %d)\n"
        "  --batch1-pattern <seq|rand>   Access pattern for batch1 (default: seq)\n"
        "  --batch1-rw <mode>            R/W mode for batch1:\n"
        "                                read|write|readwrite|ntwrite|readntwrite|clflush|clwb\n"
        "\n"
        "Batch 2 options:\n"
        "  --batch2-threads <N>          Number of bandwidth threads in batch2 (default: %d)\n"
        "  --batch2-cores <list>         Core IDs/ranges for batch2\n"
        "  --batch2-node <id>            NUMA node for batch2 buffers (default: %d)\n"
        "  --batch2-stride <bytes>       Stride for batch2 threads (default: %d)\n"
        "  --batch2-msleep <ms>          Sleep after each batch2 loop (default: %d)\n"
        "  --batch2-mem-channel <0|1>    Channel select for batch2 via base offset (default: %d)\n"
        "  --batch2-pattern <seq|rand>   Access pattern for batch2 (default: seq)\n"
        "  --batch2-rw <mode>            R/W mode for batch2:\n"
        "                                read|write|readwrite|ntwrite|readntwrite|clflush|clwb\n"
        "\n"
        "Global options:\n"
        "  -t, --duration <sec>          Test duration in seconds (default: %d)\n"
        "  -m, --buf-size <MB>           Buffer size per thread in MB (default: %d)\n"
        "  -h, --help                    Show this help\n"
        "\n"
        "Notes:\n"
        "  - Channel select is effective only when stride >= 128.\n"
        "  - If --batchX-cores is provided, thread count is inferred from that list.\n"
        "\n"
        "Example:\n"
        "  %s --batch1-threads 8 --batch1-cores 0-7 --batch1-mem-channel 0 \\\n"
        "     --batch2-threads 8 --batch2-cores 32-39 --batch2-mem-channel 1 \\\n"
        "     --batch1-node 3 --batch2-node 4 --batch1-rw ntwrite --batch2-rw ntwrite \\\n"
        "     --batch1-stride 128 --batch2-stride 128 -t 10 -m 256\n"
        "\n",
        prog,
        DEFAULT_BATCH1_THREADS,
        DEFAULT_BATCH_NODE,
        DEFAULT_BATCH_STRIDE,
        DEFAULT_BATCH_SLEEP_MS,
        DEFAULT_MEM_CHANNEL,
        DEFAULT_BATCH2_THREADS,
        DEFAULT_BATCH_NODE,
        DEFAULT_BATCH_STRIDE,
        DEFAULT_BATCH_SLEEP_MS,
        DEFAULT_MEM_CHANNEL,
        DEFAULT_DURATION_S,
        DEFAULT_BUF_SIZE_MB,
        prog);
}
