#ifndef BANDWIDTH_LATENCY_H
#define BANDWIDTH_LATENCY_H

#include <pthread.h>
#include <stdint.h>
#include <stddef.h>

/* Defaults */
#define DEFAULT_BW_THREADS        1
#define DEFAULT_LAT_CORE          0
#define DEFAULT_LAT_NODE          0
#define DEFAULT_BW_NODE           0
#define DEFAULT_LAT_STRIDE        64
#define DEFAULT_BW_STRIDE         64
#define DEFAULT_DURATION_S        20
#define DEFAULT_BUF_SIZE_MB       256
#define DEFAULT_BLOCK_SIZE        64
#define DEFAULT_MEM_CHANNEL       0
#define DEFAULT_LAT_SLEEP_MS      0
#define DEFAULT_BW_SLEEP_MS       0
#define DEFAULT_BW_SEQ_UNROLL     1
#define DEFAULT_BW_CHASE_LANES    1
#define DEFAULT_BW_BURST_US       0
#define DEFAULT_BW_IDLE_US        0
#define DEFAULT_BW_PULSE_THREADS  0
#define DEFAULT_BW_PULSE_START_US 0
#define DEFAULT_BW_PULSE_US       0
#define DEFAULT_LAT_TIMESERIES_US 0
#define MAX_BW_SEQ_UNROLL         16
#define MAX_BW_CHASE_LANES        16

#define ACCESS_SEQUENTIAL  0
#define ACCESS_RANDOM      1
#define ACCESS_CHASE       2

#define RW_READ            0
#define RW_WRITE           1
#define RW_READWRITE       2
#define RW_NTWRITE         3
#define RW_READNTWRITE     4
#define RW_CLFLUSH         5
#define RW_CLWB            6

#ifndef LAT_AVX512
#define LAT_AVX512 0
#endif
#ifndef BW_AVX512
#define BW_AVX512  0
#endif

/* Latency-thread memory access primitives */
#if LAT_AVX512
#define LAT_LOAD(addr)     asm volatile("vmovdqu64 (%[a]), %%zmm0" :: [a] "r"(addr) : "zmm0", "memory")
#define LAT_NT_LOAD(addr)  asm volatile("vmovntdqa (%[a]), %%zmm0" :: [a] "r"(addr) : "zmm0", "memory")
#define LAT_STORE(addr)    asm volatile("vmovdqu64 %%zmm0, (%[a])" :: [a] "r"(addr) : "zmm0", "memory")
#define LAT_NT_STORE(addr) asm volatile("vmovntdq %%zmm0, (%[a])" :: [a] "r"(addr) : "zmm0", "memory")
#else
#define LAT_LOAD(addr)     asm volatile("movq (%[a]), %%rax" :: [a] "r"(addr) : "rax", "memory")
#define LAT_NT_LOAD(addr)  asm volatile("movq (%[a]), %%rax" :: [a] "r"(addr) : "rax", "memory")
#define LAT_STORE(addr)    asm volatile("movq %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")
#define LAT_NT_STORE(addr) asm volatile("movnti %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")
#endif

/* Bandwidth-thread memory access primitives */
#if BW_AVX512
#define BW_LOAD(addr)      asm volatile("vmovdqu64 (%[a]), %%zmm0" :: [a] "r"(addr) : "zmm0", "memory")
#define BW_NT_LOAD(addr)   asm volatile("vmovntdqa (%[a]), %%zmm0" :: [a] "r"(addr) : "zmm0", "memory")
#define BW_STORE(addr)     asm volatile("vmovdqu64 %%zmm0, (%[a])" :: [a] "r"(addr) : "zmm0", "memory")
#define BW_NT_STORE(addr)  asm volatile("vmovntdq %%zmm0, (%[a])" :: [a] "r"(addr) : "zmm0", "memory")
#else
#define BW_LOAD(addr)      asm volatile("movq (%[a]), %%rax" :: [a] "r"(addr) : "rax", "memory")
#define BW_NT_LOAD(addr)   asm volatile("movq (%[a]), %%rax" :: [a] "r"(addr) : "rax", "memory")
#define BW_STORE(addr)     asm volatile("movq %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")
#define BW_NT_STORE(addr)  asm volatile("movnti %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")
#endif

#define BW_CLFLUSH(addr)   clflush((const void *)(addr))
#define BW_CLWB(addr)      clwb((const void *)(addr))

typedef struct {
    void      *buf;
    uint64_t  *chase_idx;
    uint64_t   count;
    uint64_t   stride;
    int        mem_channel;
    int        core_id;
    uint64_t   duration_ns;
    int        sleep_ms;
    int        rw_mode;
    int        collect_percentiles;
    uint64_t   timeseries_bin_ns;
    const char *timeseries_out;
    int        skip_warmup;
    pthread_barrier_t *start_barrier;
    double     latency_ns_avg;
    double     latency_ns_p90;
    double     latency_ns_p95;
    double     latency_ns_p99;
    uint64_t   total_accesses;
    int        percentiles_valid;
} latency_ctx_t;

typedef struct {
    void      *buf;
    uint64_t  *chase_idx;
    int        access_pattern;
    uint64_t   count;
    uint64_t   stride;
    int        mem_channel;
    int        core_id;
    uint64_t   duration_ns;
    int        sleep_ms;
    int        rw_mode;
    int        seq_unroll;
    int        chase_lanes;
    uint64_t   burst_ns;
    uint64_t   idle_ns;
    int        pulse_thread;
    uint64_t   pulse_start_ns;
    uint64_t   pulse_ns;
    pthread_barrier_t *start_barrier;
    uint64_t   total_bytes;
} bandwidth_ctx_t;

uint64_t rdtscp(void);
void mfence(void);
void clflush(const void *addr);
void clwb(const void *addr);
uint64_t gettime_ns(void);
void sfence(void);
void msleep(unsigned int ms);

int build_chasing_index(uint64_t *idx, uint64_t count, int pattern);
int pin_to_core(int core_id);
void *alloc_on_node(size_t size, int node);
int parse_int_list(const char *str, int *out, int max_count);
const char *access_pattern_to_str(int pattern);
const char *rw_mode_to_str(int rw_mode);
void usage(const char *prog);

#endif
