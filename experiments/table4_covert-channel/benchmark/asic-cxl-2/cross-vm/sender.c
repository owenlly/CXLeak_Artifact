#define _GNU_SOURCE

#include "utils.h"
#include <sched.h>

#define TIME_SLOT_US 300ULL
#define TIME_SLOT_NS (TIME_SLOT_US * 1000ULL)

#define SCAN_FREQUENCY 2
#define SENDER_BUFFER_SIZE (512ULL * 1024ULL * 1024ULL) // 512 MB

#define HEADER_SIZE 16
#define TAIL_SIZE 16
#define MSG_SIZE 2048

#ifndef THREAD_NUM
#define THREAD_NUM 15
#endif
#ifndef NUMA_NODE
#define NUMA_NODE 0
#endif
#define BLOCK_NUM 1024ULL
#define BLOCK_SIZE 64ULL // 64 B
#define STRIDE_SIZE (256ULL * 1024ULL) // 256 KB

static void create_contention(uint64_t *base_addr,
                     uint64_t block_num,
                     uint64_t stride_size,
                     uint64_t *cindex_buffer,
                     uint64_t offset)
{
    uint64_t accessed_block_num = 0;
    uint64_t curr_pos = 0;
    uint64_t next_pos = 0;
    uint64_t *curr_addr = (uint64_t *)((uint64_t)base_addr + offset);




    for (accessed_block_num = 0; accessed_block_num < block_num; accessed_block_num += 4) {
        __asm__ volatile(
            "vmovntdqa (%[addr0]), %%ymm0\n\t"
            "vmovntdqa (%[addr1]), %%ymm0\n\t"
            "vmovntdqa (%[addr2]), %%ymm0\n\t"
            "vmovntdqa (%[addr3]), %%ymm0\n\t"
            :
            : [addr0] "r" (curr_addr),
              [addr1] "r" ((uint64_t *)((uint64_t)curr_addr + stride_size)),
              [addr2] "r" ((uint64_t *)((uint64_t)curr_addr + 2 * stride_size)),
              [addr3] "r" ((uint64_t *)((uint64_t)curr_addr + 3 * stride_size))
        );

        curr_addr = (uint64_t *)((uint64_t)curr_addr + 4 * stride_size);
    }
}

static uint64_t monotonic_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ULL + t.tv_nsec;
}

static int compare_ns(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

static unsigned int calibrate_idle(uint64_t **buffers, uint64_t *indices) {
    enum { ROUNDS = 31 };
    uint64_t active[ROUNDS], sleeping[ROUNDS];
    /* Measure a complete 1-bit operation, including OpenMP scheduling. */
    for (int round = 0; round < ROUNDS; round++) {
        uint64_t begin = monotonic_ns();
        #pragma omp parallel
        {
            int tid = omp_get_thread_num();
            for (int scan = 0; scan < SCAN_FREQUENCY; scan++)
                create_contention(buffers[tid], BLOCK_NUM, STRIDE_SIZE, indices, 0);
        }
        active[round] = monotonic_ns() - begin;
    }
    /* The original machine used a fixed 60-us correction per scan. Measure
       the guest's sleep/scheduling overhead instead of assuming that value. */
    for (int round = 0; round < ROUNDS; round++) {
        uint64_t begin = monotonic_ns();
        #pragma omp parallel
        {
            usleep(1);
        }
        sleeping[round] = monotonic_ns() - begin;
    }
    qsort(active, ROUNDS, sizeof(*active), compare_ns);
    qsort(sleeping, ROUNDS, sizeof(*sleeping), compare_ns);
    uint64_t overhead = sleeping[ROUNDS / 2] > 1000 ? sleeping[ROUNDS / 2] - 1000 : 0;
    if (active[ROUNDS / 2] <= overhead + 1000) {
        fprintf(stderr, "Guest scheduling overhead exceeds the measured bit interval\n");
        exit(1);
    }
    unsigned int idle_us = (active[ROUNDS / 2] - overhead) / 1000;
    /* Match the alternating active/idle workload: continuously scanning
       above can have a different duration from scans separated by idle bits. */
    for (int pass = 0; pass < 3; pass++) {
        for (int round = 0; round < ROUNDS; round++) {
            uint64_t begin = monotonic_ns();
            #pragma omp parallel
            {
                int tid = omp_get_thread_num();
                for (int scan = 0; scan < SCAN_FREQUENCY; scan++)
                    create_contention(buffers[tid], BLOCK_NUM, STRIDE_SIZE, indices, 0);
            }
            active[round] = monotonic_ns() - begin;
            begin = monotonic_ns();
            #pragma omp parallel
            {
                usleep(idle_us);
            }
            sleeping[round] = monotonic_ns() - begin;
        }
        qsort(active, ROUNDS, sizeof(*active), compare_ns);
        qsort(sleeping, ROUNDS, sizeof(*sleeping), compare_ns);
        int64_t adjusted_ns = (int64_t)idle_us * 1000 +
            (int64_t)active[ROUNDS / 2] - (int64_t)sleeping[ROUNDS / 2];
        if (adjusted_ns < 1000) {
            fprintf(stderr, "Cannot match active and idle bit intervals\n");
            exit(1);
        }
        idle_us = (unsigned int)((adjusted_ns + 500) / 1000);
    }
    printf("Calibrated active interval: %lu ns; sleep overhead: %lu ns; idle request: %u us\n",
           active[ROUNDS / 2], overhead, idle_us);
    fflush(stdout);
    return idle_us;
}

static void set_thread_affinity(int core_id) {
    cpu_set_t cpuset;
    CPU_ZERO(&cpuset);
    CPU_SET(core_id, &cpuset);

    if (sched_setaffinity(0, sizeof(cpu_set_t), &cpuset) != 0) {
        fprintf(stderr, "Failed to set CPU affinity for core %d\n", core_id);
    }
}

int main() {
    uint64_t **sender_buffers = NULL;
    uint64_t *sender_buffer = NULL;
    uint64_t *cindex_buffer = NULL;
    uint64_t *latency_buffer_st = NULL;
    time_t elasped_time_ns = 0;
    struct timespec start, current;
    int i;

    printf("Requesting %d threads to test memory bandwidth.\n", THREAD_NUM);
    omp_set_num_threads(THREAD_NUM);

    sender_buffers = (uint64_t **)malloc(THREAD_NUM * sizeof(uint64_t *));

    for (i = 0; i < THREAD_NUM; i++) {
        sender_buffers[i] = (uint64_t *)benchmark_alloc(SENDER_BUFFER_SIZE, NUMA_NODE);
        if (sender_buffers[i] == NULL) {
            fprintf(stderr, "Failed to allocate sender_buffer for thread %d on NUMA node %d\n", i, NUMA_NODE);
            for(int j = 0; j < i; j++) numa_free(sender_buffers[j], SENDER_BUFFER_SIZE);
            free(sender_buffers);
            return -1;
        }
        memset((void *)sender_buffers[i], 0, SENDER_BUFFER_SIZE);
    }

    cindex_buffer = (uint64_t *)malloc(BLOCK_NUM * sizeof(uint64_t));
    if (cindex_buffer == NULL) {
        fprintf(stderr, "Failed to allocate cindex_buffer\n");
        for(int i = 0; i < THREAD_NUM; i++) numa_free(sender_buffers[i], SENDER_BUFFER_SIZE);
        free(sender_buffers);
        return -1;
    }
    memset((void *)cindex_buffer, 0, BLOCK_NUM * sizeof(uint64_t));
    init_chasing_index(cindex_buffer, BLOCK_NUM, 0);

    printf("Warming up...\n");
    time_t warmup_scan_time = 0;
    time_t avg_scan_time_ns = 0;
    #pragma omp parallel reduction(+:warmup_scan_time)
    {
        int tid = omp_get_thread_num();
        uint64_t *this_sender_buffer = sender_buffers[tid];
        struct timespec warmup_start, warmup_end;
        clock_gettime(CLOCK_MONOTONIC, &warmup_start);
        for (int i = 0; i < 50; i++) {
            create_contention(this_sender_buffer, BLOCK_NUM, STRIDE_SIZE, cindex_buffer, 0);
        }
        clock_gettime(CLOCK_MONOTONIC, &warmup_end);
        warmup_scan_time += (warmup_end.tv_sec - warmup_start.tv_sec) * 1000000000ULL + (warmup_end.tv_nsec - warmup_start.tv_nsec);
    }
    avg_scan_time_ns = warmup_scan_time / (50 * THREAD_NUM);
    printf("Warm-up completed. Total warm-up time: %lu ns\n", warmup_scan_time);
    printf("Average scan time: %lu ns\n", avg_scan_time_ns);


    printf("Starting the fixed benchmark message...\n");
    FILE *fp = fopen("msg_2048_random.txt", "r");
    uint64_t header_msg[HEADER_SIZE] = {1,0,1,0,1,0,1,0,1,0,1,0,1,0,1,0};
    uint64_t tail_msg[TAIL_SIZE] = {1,1,0,0,1,1,0,0,1,1,0,0,1,1,0,0};
    uint64_t msg[MSG_SIZE];
    int ch, count = 0;
    if (fp == NULL) {
        fprintf(stderr, "Failed to open msg_2048_random.txt\n");
        return -1;
    }
    while ((ch = fgetc(fp)) != EOF && count < MSG_SIZE) {
        if (ch == '0') {
            msg[count++] = 0;
        } else if (ch == '1') {
            msg[count++] = 1;
        }
    }
    fclose(fp);

    uint64_t msg_bit = 0;
    srand(time(NULL));
    for  (i = 0; i < MSG_SIZE; i++) {
    }

    if (count != MSG_SIZE) { fprintf(stderr, "Incomplete benchmark payload\n"); return 1; }
    unsigned int zero_sleep_us = calibrate_idle(sender_buffers, cindex_buffer);
    benchmark_ready("sender");
    if (getenv("CXLEAK_WAIT_START")) {
        while (access("start.signal", F_OK) != 0) usleep(1000);
    }
    /* Rewarm after the receiver-initialization wait, before the preamble. */
    #pragma omp parallel
    {
        int tid = omp_get_thread_num();
        for (int scan = 0; scan < 8; scan++)
            create_contention(sender_buffers[tid], BLOCK_NUM, STRIDE_SIZE, cindex_buffer, 0);
        usleep(zero_sleep_us);
    }
    uint64_t bit_durations[2][MSG_SIZE + HEADER_SIZE + TAIL_SIZE];
    int bit_counts[2] = {0, 0};
    for (i = 0; i < MSG_SIZE + HEADER_SIZE + TAIL_SIZE; i++) {
        if (i < HEADER_SIZE) {
            msg_bit = header_msg[i];
        } else if (i < HEADER_SIZE + MSG_SIZE) {
            msg_bit = msg[i - HEADER_SIZE];
        } else {
            msg_bit = tail_msg[i - HEADER_SIZE - MSG_SIZE];
        }

        uint64_t bit_begin = monotonic_ns();
        if (msg_bit == 1) {
            #pragma omp parallel
            {
                int tid = omp_get_thread_num();
                uint64_t *this_sender_buffer = sender_buffers[tid];
                struct timespec thread_current;
                uint64_t thread_scan_num = 0;


                for (int i = 0; i < SCAN_FREQUENCY; i++) {
                    create_contention(this_sender_buffer, BLOCK_NUM, STRIDE_SIZE, cindex_buffer, 0);
                }

            }
        }
        else if (msg_bit == 0) {
            #pragma omp parallel
            {
                usleep(zero_sleep_us);
            }

        }
        bit_durations[msg_bit][bit_counts[msg_bit]++] = monotonic_ns() - bit_begin;
    }

    for (int bit = 0; bit < 2; bit++) {
        qsort(bit_durations[bit], bit_counts[bit], sizeof(uint64_t), compare_ns);
        printf("Measured bit %d median interval: %lu ns\n", bit,
               bit_durations[bit][bit_counts[bit] / 2]);
    }

    for (i = 0; i < THREAD_NUM; i++) {
        if(sender_buffers[i]) numa_free(sender_buffers[i], SENDER_BUFFER_SIZE);
    }
    free(sender_buffers);
    free(cindex_buffer);
}
