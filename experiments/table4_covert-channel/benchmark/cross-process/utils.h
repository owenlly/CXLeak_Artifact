#ifndef UTILS_H
#define UTILS_H

#include <stdio.h>
#include <stdlib.h>
#include <numa.h>
#include <immintrin.h>
#include <stdint.h>
#include <x86intrin.h>
#include <unistd.h>
#include <time.h>
#include <omp.h>
#include <string.h>
#include <errno.h>
#include <sys/mman.h>
#include <numaif.h>
#ifndef MAP_HUGE_2MB
#define MAP_HUGE_2MB (21 << MAP_HUGE_SHIFT)
#endif


/* Explicit 2 MiB pages preserve the page-offset mapping used by the paper. */
static void *benchmark_alloc(size_t bytes, int node) {
    void *p = mmap(NULL, bytes, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_HUGETLB | MAP_HUGE_2MB, -1, 0);
    if (p == MAP_FAILED) {
        perror("mmap 2 MiB hugepages"); exit(1);
    }
    unsigned long mask = 1UL << node;
    if (mbind(p, bytes, MPOL_BIND, &mask, sizeof(mask) * 8, 0)) {
        perror("mbind benchmark memory"); munmap(p, bytes); exit(1);
    }
    return p;
}

static void benchmark_ready(const char *role) {
    fprintf(stderr, "AE_READY %s\n", role);
    fflush(stderr);
}

static inline __attribute__((always_inline)) uint64_t pch_rdtscp(void)
{
    uint32_t lo, hi;
    asm volatile (
        "rdtscp\n\t"
        "lfence\n\t"
        : "=a" (lo), "=d" (hi)
        :: "%rcx"
    );
    return ((uint64_t)hi << 32) | lo;
}

static inline __attribute__((always_inline)) void pch_serialization(void)
{
    uint32_t eax = 0;
    uint32_t ebx, ecx, edx;
    __asm__ __volatile__(
        "cpuid\n\t"
        "mfence\n\t"
        : "=a" (eax), "=b" (ebx), "=c" (ecx), "=d" (edx)
        : "0" (eax)
    );
}

static inline __attribute__((always_inline)) void pch_mfence(void)
{
    asm volatile("mfence");
}

static inline __attribute__((always_inline)) void pch_clflushopt(void *addr)
{
    asm volatile("clflushopt (%0)" :: "r"(addr));
}

static inline int get_rand(uint64_t *rd, uint64_t range)
{
    uint8_t ok;
    int i = 0;
    for (i = 0; i < 32; i++) {
        asm volatile(
            "rdrand %0\n\t"
            "setc   %1\n\t"
            : "=r"(*rd), "=qm"(ok)
        );
        if (ok) {
            *rd = *rd % range;
            return 0;
        }
    }

    return 1;
}

static int init_chasing_index(uint64_t *cindex, uint64_t csize, uint64_t access_order)
{
    uint64_t curr_pos = 0;
    uint64_t next_pos = 0;
    uint64_t i = 0;
    int ret = 0;

    // pr_info("%s: csize: %llu\n", __func__, csize);

    if (access_order == 0) {
        for (i = 0; i < csize - 1; i++) {
            do {
                ret = get_rand(&next_pos, csize);
                if (ret != 0)
                    return 1;
            } while ((cindex[next_pos] != 0) || (next_pos == curr_pos));
            cindex[curr_pos] = next_pos;
            // printf("cindex[%lu]\t= %lu\n", curr_pos, cindex[curr_pos]);
            curr_pos = next_pos;
        }
        // pr_info("%s: generating random cindex...\n", __func__);
    }
    else {
        for (i = 0; i < csize - 1; i++) {
            next_pos = curr_pos + 1;
            cindex[curr_pos] = next_pos;
            // printf("cindex[%lu]\t= %lu\n", curr_pos, cindex[curr_pos]);
            curr_pos++;
        }
        // pr_info("%s: generating sequential cindex...\n", __func__);
    }
    return 0;
}

#endif