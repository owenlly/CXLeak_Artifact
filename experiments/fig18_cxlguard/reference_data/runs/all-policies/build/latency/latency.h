#ifndef LATENCY_H
#define LATENCY_H

#include <pthread.h>
#include <stdint.h>
#include <stddef.h>

#define DEFAULT_CORE          0
#define DEFAULT_NODE          0
#define DEFAULT_STRIDE        64
#define DEFAULT_DURATION_S    20
#define DEFAULT_BUF_SIZE_MB   256
#define DEFAULT_BLOCK_SIZE    64
#define DEFAULT_MEM_CHANNEL   0
#define DEFAULT_SLEEP_MS      0

#define ACCESS_SEQUENTIAL  0
#define ACCESS_RANDOM      1

#define RW_READ            0
#define RW_WRITE           1
#define RW_READWRITE       2
#define RW_NTWRITE         3
#define RW_READNTWRITE     4

#define LAT_LOAD(addr)     asm volatile("movq (%[a]), %%rax" :: [a] "r"(addr) : "rax", "memory")
#define LAT_STORE(addr)    asm volatile("movq %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")
#define LAT_NT_STORE(addr) asm volatile("movnti %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")

typedef struct {
    void      *buf;
    uint64_t  *chase_idx;
    uint64_t   count;
    uint64_t   stride;
    int        mem_channel;
    int        core_id;
    uint64_t   duration_ns;
    int        sleep_ms;
    int        log_every_rounds;
    int        rw_mode;
    int        collect_percentiles;
    double     latency_ns_avg;
    double     latency_ns_p90;
    double     latency_ns_p95;
    double     latency_ns_p99;
    uint64_t   total_accesses;
    int        percentiles_valid;
} latency_ctx_t;

uint64_t rdtscp(void);
void mfence(void);
void clflush(const void *addr);
uint64_t gettime_ns(void);
void msleep(unsigned int ms);

int build_chasing_index(uint64_t *idx, uint64_t count, int pattern);
int pin_to_core(int core_id);
void *alloc_on_node(size_t size, int node);
const char *rw_mode_to_str(int rw_mode);

#endif
