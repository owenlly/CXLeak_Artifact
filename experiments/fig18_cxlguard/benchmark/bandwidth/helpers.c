#define _GNU_SOURCE

#include "bandwidth.h"

#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <numa.h>
#include <numaif.h>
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
    CPU_ZERO(&cpuset);
    CPU_SET(core_id, &cpuset);
    return pthread_setaffinity_np(pthread_self(), sizeof(cpuset), &cpuset);
}

void *alloc_on_node(size_t size, int node)
{
    void *p = numa_alloc_onnode(size, node);
    if (!p)
        return NULL;
    memset(p, 0xAA, size);
    size_t page_count = (size + 4095) / 4096;
    void **pages = malloc(page_count * sizeof(*pages));
    int *status = malloc(page_count * sizeof(*status));
    if (!pages || !status) { fprintf(stderr, "NUMA check allocation failed\n"); exit(1); }
    for (size_t i = 0; i < page_count; i++) pages[i] = (char *)p + i * 4096;
    if (numa_move_pages(0, page_count, pages, NULL, status, 0)) {
        perror("NUMA placement query"); exit(1);
    }
    for (size_t i = 0; i < page_count; i++) {
        if (status[i] != node) { fprintf(stderr, "Wrong NUMA allocation\n"); exit(1); }
    }
    printf("PLACEMENT: node=%d pages=%zu verified=1\n", node, page_count);
    free(pages); free(status);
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
        while (isspace((unsigned char)*tok)) tok++;
        if (*tok == '\0') { free(dup); return -1; }
        char *dash = strchr(tok, '-');
        if (!dash) {
            char *endp = NULL;
            long v = strtol(tok, &endp, 10);
            while (endp && isspace((unsigned char)*endp)) endp++;
            if (!endp || *endp != '\0' || v < INT_MIN || v > INT_MAX || n >= max_count) {
                free(dup); return -1;
            }
            out[n++] = (int)v;
        } else {
            *dash = '\0';
            char *lo_s = tok, *hi_s = dash + 1;
            while (isspace((unsigned char)*lo_s)) lo_s++;
            while (isspace((unsigned char)*hi_s)) hi_s++;
            if (*lo_s == '\0' || *hi_s == '\0') { free(dup); return -1; }
            long lo = strtol(lo_s, NULL, 10);
            long hi = strtol(hi_s, NULL, 10);
            int step = (lo <= hi) ? 1 : -1;
            for (long v = lo;; v += step) {
                if (n >= max_count) { free(dup); return -1; }
                out[n++] = (int)v;
                if (v == hi) break;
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
    case RW_READ:        return "read";
    case RW_WRITE:       return "write";
    case RW_READWRITE:   return "readwrite";
    case RW_NTWRITE:     return "ntwrite";
    case RW_READNTWRITE: return "readntwrite";
    case RW_CLFLUSH:     return "clflush";
    case RW_CLWB:        return "clwb";
    default:             return "unknown";
    }
}
