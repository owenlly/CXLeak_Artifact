#ifndef BANDWIDTH_BANDWIDTH_H
#define BANDWIDTH_BANDWIDTH_H

#include <pthread.h>
#include <stddef.h>
#include <stdint.h>

#define MAX_BATCH_THREADS         256
#define DEFAULT_BATCH1_THREADS    1
#define DEFAULT_BATCH2_THREADS    1
#define DEFAULT_BATCH_NODE        0
#define DEFAULT_BATCH_STRIDE      64
#define DEFAULT_DURATION_S        20
#define DEFAULT_BUF_SIZE_MB       256
#define DEFAULT_BLOCK_SIZE        64
#define DEFAULT_MEM_CHANNEL       0
#define DEFAULT_BATCH_SLEEP_MS    0

#define ACCESS_SEQUENTIAL         0
#define ACCESS_RANDOM             1

#define RW_READ                   0
#define RW_WRITE                  1
#define RW_READWRITE              2
#define RW_NTWRITE                3
#define RW_READNTWRITE            4
#define RW_CLFLUSH                5
#define RW_CLWB                   6

#ifndef BW_AVX512
#define BW_AVX512 0
#endif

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
    const char *name;
    int         batch_id;
    int         threads_num;
    int         node;
    uint64_t    stride;
    int         mem_channel;
    int         pattern;
    int         rw_mode;
    int         sleep_ms;
    int         threads_set;
    int         cores_explicit;
    int         cores[MAX_BATCH_THREADS];
} batch_config_t;

typedef struct {
    const char        *batch_name;
    int                batch_id;
    int                thread_idx;
    void              *buf;
    uint64_t          *chase_idx;
    int                access_pattern;
    uint64_t           count;
    uint64_t           stride;
    int                mem_channel;
    int                core_id;
    uint64_t           duration_ns;
    int                sleep_ms;
    int                rw_mode;
    pthread_barrier_t *start_barrier;
    uint64_t           total_bytes;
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
int verify_on_node(void *buffer, size_t size, int node, const char *phase);
int parse_int_list(const char *str, int *out, int max_count);
const char *rw_mode_to_str(int rw_mode);
void usage(const char *prog);

#endif
