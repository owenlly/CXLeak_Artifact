#ifndef CXL_IO_TEST_H
#define CXL_IO_TEST_H

#include <pthread.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

#define SYSFS_PCI_DEVICES "/sys/bus/pci/devices"
#define DEFAULT_BDF "0000:16:00.0"
#define MAX_BW_THREADS 256
#define DEFAULT_LAT_CORE 0
#define DEFAULT_LAT_DURATION_S 10
#define DEFAULT_BW_DURATION_S 20
#define DEFAULT_BUF_SIZE_MB 256
#define DEFAULT_BW_NODE 2
#define DEFAULT_BW_STRIDE 64
#define DEFAULT_BW_SLEEP_MS 0
#define DEFAULT_BW_MEM_CHANNEL 0
#define DEFAULT_BLOCK_SIZE 64

#define ACCESS_SEQUENTIAL 0
#define ACCESS_RANDOM 1

#define RW_READ 0
#define RW_WRITE 1
#define RW_READWRITE 2
#define RW_NTWRITE 3
#define RW_READNTWRITE 4
#define RW_CLFLUSH 5
#define RW_CLWB 6

#define BW_LOAD(addr) __asm__ __volatile__("movq (%[a]), %%rax" :: [a] "r"(addr) : "rax", "memory")
#define BW_STORE(addr) __asm__ __volatile__("movq %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")
#define BW_NT_STORE(addr) __asm__ __volatile__("movnti %%rax, (%[a])" :: [a] "r"(addr) : "rax", "memory")

typedef enum {
    LAT_MODE_NONE = 0,
    LAT_MODE_CFG,
    LAT_MODE_BAR,
} lat_mode_t;

typedef struct {
    const char *bdf;
    lat_mode_t lat_mode;
    off_t cfg_offset;
    size_t cfg_width;
    unsigned int bar_index;
    off_t bar_offset;
    size_t bar_width;
    int lat_core;
    int lat_duration_s;
    int bw_duration_s;
    int bw_node;
    uint64_t bw_stride;
    int bw_pattern;
    int bw_rw;
    int bw_sleep_ms;
    int bw_mem_channel;
    uint64_t buf_size_mb;
    int bw_threads_num;
    int bw_cores[MAX_BW_THREADS];
} options_t;

typedef struct {
    uint64_t avg_cycles;
    uint64_t min_cycles;
    uint64_t max_cycles;
    uint64_t accesses;
    int error;
} latency_result_t;

typedef struct {
    void *buf;
    uint64_t *chase_idx;
    int access_pattern;
    uint64_t count;
    uint64_t stride;
    int mem_channel;
    int core_id;
    int sleep_ms;
    int rw_mode;
    pthread_barrier_t *start_barrier;
    volatile sig_atomic_t *stop_flag;
    uint64_t duration_ns;
    uint64_t total_bytes;
} bandwidth_ctx_t;

typedef struct {
    const options_t *opts;
    pthread_barrier_t *start_barrier;
    volatile sig_atomic_t *stop_flag;
    latency_result_t result;
} latency_thread_ctx_t;

#endif
