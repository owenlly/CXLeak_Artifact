#define _GNU_SOURCE

#include "utils.h"

#define MAX_SAMPLES 100000ULL
#define RECEIVER_BUFFER_SIZE (512ULL * 1024ULL * 1024ULL) // 512 MB
#define TIME_SLOT_NS 50ULL
#define SCAN_TIME_S 2

#ifndef NUMA_NODE
#define NUMA_NODE 0
#endif
#define BLOCK_NUM 4
#define STRIDE_SIZE 128
#define CHANNEL_NUM 0
#define THRESHOLD 350ULL

static uint64_t load_mem(uint64_t *base_addr,
                         uint64_t block_num,
                         uint64_t stride_size,
                         uint64_t *cindex_buffer,
                         uint64_t offset)
{
    uint64_t sum_latency = 0;
    uint64_t accessed_block_num = 0;
    uint64_t curr_pos = 0;
    uint64_t next_pos = 0;
    uint64_t start = 0, end = 0;
    uint64_t *curr_addr;

    if (stride_size >= 128) {
        base_addr = (uint64_t *)((uint64_t)base_addr + 64 * CHANNEL_NUM);
    }

    for (accessed_block_num = 0; accessed_block_num < block_num; accessed_block_num++) {
        curr_addr = (uint64_t *)((uint64_t)base_addr + curr_pos * stride_size + offset);

        pch_mfence();
        start = pch_rdtscp();

        __asm__ volatile(
            "vmovntdqa (%[addr]), %%ymm0\n\t"
            :
            : [addr] "b" (curr_addr)
        );

        pch_mfence();
        end = pch_rdtscp();
        sum_latency += end - start;
        pch_clflushopt(curr_addr);
        next_pos = cindex_buffer[curr_pos];
        curr_pos = next_pos;
    }

    return (sum_latency / block_num);
}

int main() {
    uint64_t *receiver_buffer = NULL;
    uint64_t *cindex_buffer = NULL;
    uint64_t *time_log = NULL;
    uint16_t *latency_log = NULL;
    uint64_t sum_latency = 0, avg_latency = 0;
    struct timespec start, current;
    uint64_t elasped_time_ns = 0;
    uint64_t sample_count = 0;
    struct timespec sleep_time = {0, TIME_SLOT_NS};
    int i;

    if (numa_available() < 0) {
        fprintf(stderr, "NUMA is not available on this system\n");
        return -1;
    }

    uint64_t start_cycle, end_cycle, cycle_diff;
    struct timespec start_time, end_time;
    uint64_t ns_diff;
    double ns_per_cycle;
    start_cycle = pch_rdtscp();
    clock_gettime(CLOCK_MONOTONIC, &start_time);

    receiver_buffer = (uint64_t *)benchmark_alloc(RECEIVER_BUFFER_SIZE, NUMA_NODE);
    memset((void *)receiver_buffer, 0, RECEIVER_BUFFER_SIZE);

    cindex_buffer = (uint64_t *)malloc(BLOCK_NUM * sizeof(uint64_t));
    memset((void *)cindex_buffer, 0, BLOCK_NUM * sizeof(uint64_t));

    time_log = (uint64_t *)malloc(MAX_SAMPLES * sizeof(uint64_t));
    memset((void *)time_log, 0, MAX_SAMPLES * sizeof(uint64_t));

    latency_log = (uint16_t *)malloc(MAX_SAMPLES * sizeof(uint16_t));
    memset((void *)latency_log, 0, MAX_SAMPLES * sizeof(uint16_t));

    end_cycle = pch_rdtscp();
    clock_gettime(CLOCK_MONOTONIC, &end_time);
    cycle_diff = end_cycle - start_cycle;
    ns_diff = (end_time.tv_sec - start_time.tv_sec) * 1000000000ULL + 
              (end_time.tv_nsec - start_time.tv_nsec);
    ns_per_cycle = (double)ns_diff / (double)cycle_diff;

    // Warm-up
    // for (i = 0; i < 8; i++) {
    //     load_mem(receiver_buffer, BLOCK_NUM, STRIDE_SIZE, cindex_buffer);
    // }

    init_chasing_index(cindex_buffer, BLOCK_NUM, 1);

    struct timespec warmup_start, warmup_end;
    benchmark_ready("receiver");
    clock_gettime(CLOCK_MONOTONIC, &start);
    while (1) {
        avg_latency = load_mem(receiver_buffer, BLOCK_NUM, STRIDE_SIZE, cindex_buffer, 0);
        clock_gettime(CLOCK_MONOTONIC, &current);
        elasped_time_ns = (current.tv_sec - start.tv_sec) * 1000000000ULL + (current.tv_nsec - start.tv_nsec);

        if (sample_count < MAX_SAMPLES) {
            time_log[sample_count] = elasped_time_ns;
            latency_log[sample_count] = avg_latency;
            sample_count++;
        }

        if (elasped_time_ns >= SCAN_TIME_S * 1e9) {
            break;
        }

        nanosleep(&sleep_time, NULL);
        // usleep(TIME_SLOT_NS / 1000);
    }

    for (i = 0; i < sample_count; i++) {
        printf("%lu ns: %lu cycles\n", time_log[i], (uint64_t)(latency_log[i] * ns_per_cycle));
        // latency_log[i] = (uint16_t)(latency_log[i] * ns_per_cycle);
        // if (latency_log[i] > THRESHOLD) {
        //     printf("%lu ns: 1\n", time_log[i]);
        // } else {
        //     printf("%lu ns: 0\n", time_log[i]);
        // }
    }

    numa_free(receiver_buffer, RECEIVER_BUFFER_SIZE);
    free(cindex_buffer);
    free(time_log);
    free(latency_log);
}
