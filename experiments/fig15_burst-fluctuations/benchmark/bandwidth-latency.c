/**
 * bandwidth-latency.c
 *
 * Userspace bandwidth-latency contention test.
 *
 * One latency thread measures per-access latency (with clflush to bypass cache).
 * X bandwidth threads generate memory traffic concurrently.
 *
 * User-controllable parameters:
 *   - Number of bandwidth threads
 *   - Core affinity for latency thread and each bandwidth thread
 *   - NUMA node for latency and bandwidth memory allocation
 *   - Stride size for latency and bandwidth threads
 *   - Access pattern for latency and bandwidth
 *     (latency: sequential/random; bandwidth: sequential/random/chase)
 *   - Bandwidth-side per-thread MLP controls for seq read and chase read
 *   - Buffer size per thread
 *   - Test duration
 *
 * Build:
 *   make
 *
 * Usage:
 *   ./bandwidth-latency [options]
 *
 * Requires: libnuma (link with -lnuma -lpthread)
 */

#define _GNU_SOURCE
#include "bandwidth-latency.h"

#include <errno.h>
#include <getopt.h>
#include <numa.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* ------------------------------------------------------------------ */
/* Global stop flag                                                   */
/* ------------------------------------------------------------------ */
static volatile int g_stop = 0;

static void sig_handler(int sig)
{
    (void)sig;
    g_stop = 1;
}

static int cmp_u64(const void *a, const void *b)
{
    const uint64_t va = *(const uint64_t *)a;
    const uint64_t vb = *(const uint64_t *)b;

    if (va < vb)
        return -1;
    if (va > vb)
        return 1;
    return 0;
}

static int append_latency_sample(uint64_t **samples,
                                 uint64_t *sample_count,
                                 uint64_t *sample_capacity,
                                 uint64_t sample_cycles)
{
    if (*sample_count == *sample_capacity) {
        uint64_t new_capacity = (*sample_capacity == 0) ? 1ULL : (*sample_capacity * 2ULL);
        uint64_t *new_samples;

        if (new_capacity < *sample_capacity)
            return -1;

        new_samples = realloc(*samples, new_capacity * sizeof(**samples));
        if (new_samples == NULL)
            return -1;

        *samples = new_samples;
        *sample_capacity = new_capacity;
    }

    (*samples)[*sample_count] = sample_cycles;
    (*sample_count)++;
    return 0;
}

static uint64_t percentile_nearest_rank(const uint64_t *sorted_samples,
                                        uint64_t sample_count,
                                        uint64_t percentile_num,
                                        uint64_t percentile_den)
{
    uint64_t rank;

    if (sample_count == 0 || percentile_den == 0)
        return 0;

    rank = (percentile_num * sample_count + percentile_den - 1) / percentile_den;
    if (rank == 0)
        rank = 1;
    if (rank > sample_count)
        rank = sample_count;
    return sorted_samples[rank - 1];
}

static void write_latency_timeseries_csv(const char *path,
                                         uint64_t bin_ns,
                                         const uint64_t *bin_cycles,
                                         const uint64_t *bin_samples,
                                         uint64_t bin_count,
                                         double ns_per_cycle)
{
    FILE *f;

    if (path == NULL || bin_ns == 0 || bin_cycles == NULL || bin_samples == NULL)
        return;

    f = fopen(path, "w");
    if (f == NULL) {
        fprintf(stderr, "[latency] WARNING: failed to open time-series output %s: %s\n",
                path, strerror(errno));
        return;
    }

    fprintf(f, "bin_start_us,bin_end_us,avg_latency_ns,samples\n");
    for (uint64_t bin = 0; bin < bin_count; bin++) {
        double avg_ns = 0.0;
        double start_us = (double)(bin * bin_ns) / 1000.0;
        double end_us = (double)((bin + 1) * bin_ns) / 1000.0;

        if (bin_samples[bin] > 0)
            avg_ns = ((double)bin_cycles[bin] * ns_per_cycle) / (double)bin_samples[bin];

        fprintf(f, "%.3f,%.3f,%.6f,%lu\n",
                start_us, end_us, avg_ns, bin_samples[bin]);
    }

    fclose(f);
}

static int build_pointer_chase_buffer(void *buf,
                                      uint64_t count,
                                      uint64_t stride,
                                      const uint64_t *chase_idx)
{
    uint8_t *base = (uint8_t *)buf;

    if (count == 0 || stride < sizeof(uintptr_t) || chase_idx == NULL)
        return -1;

    for (uint64_t i = 0; i < count; i++) {
        uint64_t next_idx = chase_idx[i];
        uintptr_t next_addr;

        if (next_idx >= count)
            return -1;

        next_addr = (uintptr_t)(base + next_idx * stride);
        memcpy(base + i * stride, &next_addr, sizeof(next_addr));
    }

    return 0;
}

static int build_pointer_chase_lanes_buffer(void *buf,
                                            uint64_t count,
                                            uint64_t stride,
                                            int lanes,
                                            const uint64_t *lane_chase_idx)
{
    uint8_t *base = (uint8_t *)buf;
    uint64_t lane_count;

    if (lanes <= 0)
        return -1;

    lane_count = count / (uint64_t)lanes;
    if (lane_count == 0)
        return -1;

    for (int lane = 0; lane < lanes; lane++) {
        uint8_t *lane_base = base + (uint64_t)lane * lane_count * stride;
        if (build_pointer_chase_buffer(lane_base, lane_count, stride, lane_chase_idx) != 0)
            return -1;
    }

    return 0;
}

static inline uintptr_t chase_load(uintptr_t addr)
{
    uintptr_t next;

    asm volatile("movq (%1), %0"
                 : "=r"(next)
                 : "r"((const void *)addr)
                 : "memory");
    return next;
}

static inline int is_supported_seq_unroll(int seq_unroll)
{
    return seq_unroll == 1 ||
           seq_unroll == 2 ||
           seq_unroll == 4 ||
           seq_unroll == 8 ||
           seq_unroll == 16;
}

static inline int is_supported_chase_lanes(int chase_lanes)
{
    return chase_lanes == 1 ||
           chase_lanes == 2 ||
           chase_lanes == 4 ||
           chase_lanes == 8 ||
           chase_lanes == 16;
}

static inline void seq_read_unrolled(uint8_t *base,
                                     uint64_t stream_pos,
                                     uint64_t stride,
                                     int seq_unroll)
{
    switch (seq_unroll) {
    case 16:
        BW_LOAD(base + (stream_pos + 0) * stride);
        BW_LOAD(base + (stream_pos + 1) * stride);
        BW_LOAD(base + (stream_pos + 2) * stride);
        BW_LOAD(base + (stream_pos + 3) * stride);
        BW_LOAD(base + (stream_pos + 4) * stride);
        BW_LOAD(base + (stream_pos + 5) * stride);
        BW_LOAD(base + (stream_pos + 6) * stride);
        BW_LOAD(base + (stream_pos + 7) * stride);
        BW_LOAD(base + (stream_pos + 8) * stride);
        BW_LOAD(base + (stream_pos + 9) * stride);
        BW_LOAD(base + (stream_pos + 10) * stride);
        BW_LOAD(base + (stream_pos + 11) * stride);
        BW_LOAD(base + (stream_pos + 12) * stride);
        BW_LOAD(base + (stream_pos + 13) * stride);
        BW_LOAD(base + (stream_pos + 14) * stride);
        BW_LOAD(base + (stream_pos + 15) * stride);
        break;
    case 8:
        BW_LOAD(base + (stream_pos + 0) * stride);
        BW_LOAD(base + (stream_pos + 1) * stride);
        BW_LOAD(base + (stream_pos + 2) * stride);
        BW_LOAD(base + (stream_pos + 3) * stride);
        BW_LOAD(base + (stream_pos + 4) * stride);
        BW_LOAD(base + (stream_pos + 5) * stride);
        BW_LOAD(base + (stream_pos + 6) * stride);
        BW_LOAD(base + (stream_pos + 7) * stride);
        break;
    case 4:
        BW_LOAD(base + (stream_pos + 0) * stride);
        BW_LOAD(base + (stream_pos + 1) * stride);
        BW_LOAD(base + (stream_pos + 2) * stride);
        BW_LOAD(base + (stream_pos + 3) * stride);
        break;
    case 2:
        BW_LOAD(base + (stream_pos + 0) * stride);
        BW_LOAD(base + (stream_pos + 1) * stride);
        break;
    default:
        BW_LOAD(base + stream_pos * stride);
        break;
    }
}

static inline void chase_load_unrolled(uintptr_t *chase_pos, int chase_lanes)
{
    switch (chase_lanes) {
    case 16:
        chase_pos[0] = chase_load(chase_pos[0]);
        chase_pos[1] = chase_load(chase_pos[1]);
        chase_pos[2] = chase_load(chase_pos[2]);
        chase_pos[3] = chase_load(chase_pos[3]);
        chase_pos[4] = chase_load(chase_pos[4]);
        chase_pos[5] = chase_load(chase_pos[5]);
        chase_pos[6] = chase_load(chase_pos[6]);
        chase_pos[7] = chase_load(chase_pos[7]);
        chase_pos[8] = chase_load(chase_pos[8]);
        chase_pos[9] = chase_load(chase_pos[9]);
        chase_pos[10] = chase_load(chase_pos[10]);
        chase_pos[11] = chase_load(chase_pos[11]);
        chase_pos[12] = chase_load(chase_pos[12]);
        chase_pos[13] = chase_load(chase_pos[13]);
        chase_pos[14] = chase_load(chase_pos[14]);
        chase_pos[15] = chase_load(chase_pos[15]);
        break;
    case 8:
        chase_pos[0] = chase_load(chase_pos[0]);
        chase_pos[1] = chase_load(chase_pos[1]);
        chase_pos[2] = chase_load(chase_pos[2]);
        chase_pos[3] = chase_load(chase_pos[3]);
        chase_pos[4] = chase_load(chase_pos[4]);
        chase_pos[5] = chase_load(chase_pos[5]);
        chase_pos[6] = chase_load(chase_pos[6]);
        chase_pos[7] = chase_load(chase_pos[7]);
        break;
    case 4:
        chase_pos[0] = chase_load(chase_pos[0]);
        chase_pos[1] = chase_load(chase_pos[1]);
        chase_pos[2] = chase_load(chase_pos[2]);
        chase_pos[3] = chase_load(chase_pos[3]);
        break;
    case 2:
        chase_pos[0] = chase_load(chase_pos[0]);
        chase_pos[1] = chase_load(chase_pos[1]);
        break;
    default:
        chase_pos[0] = chase_load(chase_pos[0]);
        break;
    }
}

/* ------------------------------------------------------------------ */
/* Latency thread: pointer-chasing with clflush before each access    */
/* ------------------------------------------------------------------ */
static void *latency_thread_fn(void *arg)
{
    latency_ctx_t *ctx = (latency_ctx_t *)arg;

    if (pin_to_core(ctx->core_id) != 0) {
        fprintf(stderr, "[latency] WARNING: failed to pin to core %d: %s\n",
                ctx->core_id, strerror(errno));
    }

    uint64_t lat_ch_offset = (ctx->stride >= 128 && ctx->mem_channel == 1) ? 64ULL : 0ULL;
    uint8_t *base = (uint8_t *)((uint64_t)ctx->buf + lat_ch_offset);
    uint64_t *chase = ctx->chase_idx;
    uint64_t count = (lat_ch_offset == 64ULL) ? (ctx->count - 1) : ctx->count;
    uint64_t stride = ctx->stride;
    uint64_t duration_ns = ctx->duration_ns;
    int sleep_ms = ctx->sleep_ms;
    int rw_mode = ctx->rw_mode;
    int collect_percentiles = ctx->collect_percentiles;
    uint64_t timeseries_bin_ns = ctx->timeseries_bin_ns;
    const char *timeseries_out = ctx->timeseries_out;

    /* Calibrate ns/cycle */
    struct timespec ts0, ts1;
    uint64_t c0, c1;
    clock_gettime(CLOCK_MONOTONIC, &ts0);
    c0 = rdtscp();
    usleep(10000); /* 10 ms */
    c1 = rdtscp();
    clock_gettime(CLOCK_MONOTONIC, &ts1);
    uint64_t dns = (ts1.tv_sec - ts0.tv_sec) * 1000000000ULL +
                   (ts1.tv_nsec - ts0.tv_nsec);
    double ns_per_cycle = (double)dns / (double)(c1 - c0);

    uint64_t total_cycles = 0;
    uint64_t total_accesses = 0;
    uint64_t pos = 0;
    uint64_t *latency_samples = NULL;
    uint64_t latency_sample_count = 0;
    uint64_t latency_sample_capacity = collect_percentiles ? count : 0;
    uint64_t *timeseries_cycles = NULL;
    uint64_t *timeseries_samples = NULL;
    uint64_t timeseries_bin_count = 0;

    if (collect_percentiles && latency_sample_capacity > 0) {
        latency_samples = malloc((size_t)latency_sample_capacity * sizeof(*latency_samples));
        if (latency_samples == NULL) {
            fprintf(stderr,
                    "[latency] WARNING: failed to preallocate latency sample buffer for one round; falling back to avg-only stats\n");
            latency_sample_capacity = 0;
            collect_percentiles = 0;
        }
    }

    if (timeseries_bin_ns > 0 && timeseries_out != NULL) {
        timeseries_bin_count = duration_ns / timeseries_bin_ns + 2;
        timeseries_cycles = calloc((size_t)timeseries_bin_count, sizeof(*timeseries_cycles));
        timeseries_samples = calloc((size_t)timeseries_bin_count, sizeof(*timeseries_samples));
        if (timeseries_cycles == NULL || timeseries_samples == NULL) {
            fprintf(stderr,
                    "[latency] WARNING: failed to allocate latency time-series bins; disabling time-series output\n");
            free(timeseries_cycles);
            free(timeseries_samples);
            timeseries_cycles = NULL;
            timeseries_samples = NULL;
            timeseries_bin_count = 0;
            timeseries_bin_ns = 0;
            timeseries_out = NULL;
        }
    }

    if (ctx->start_barrier) {
        int barrier_ret = pthread_barrier_wait(ctx->start_barrier);
        if (barrier_ret != 0 && barrier_ret != PTHREAD_BARRIER_SERIAL_THREAD) {
            fprintf(stderr, "[latency] ERROR: pthread_barrier_wait failed: %d\n", barrier_ret);
            return NULL;
        }
    }

    if (!ctx->skip_warmup)
        sleep(1); /* small delay to let bandwidth threads ramp up */

    uint64_t start_ns = gettime_ns();
    uint64_t start_cycles = rdtscp();

    while (!g_stop) {
        uint64_t now_ns = gettime_ns();
        if (now_ns - start_ns >= duration_ns)
            break;

        /* Walk through the full chain once */
        uint64_t i;
        for (i = 0; i < count && !g_stop; i++) {
            volatile uint8_t *addr = base + pos * stride;

            /* Flush the line so the next access goes to memory */
            clflush((const void *)addr);
            mfence();

            uint64_t t0 = rdtscp();

            if (rw_mode == RW_READ) {
                LAT_LOAD(addr);
            } else if (rw_mode == RW_WRITE) {
                LAT_STORE(addr);
            } else if (rw_mode == RW_NTWRITE) {
                LAT_NT_STORE(addr);
            } else if (rw_mode == RW_READWRITE) {
                if (i & 1)  LAT_LOAD(addr);
                else        LAT_STORE(addr);
            } else { /* RW_READNTWRITE */
                if (i & 1)  LAT_LOAD(addr);
                else        LAT_NT_STORE(addr);
            }

            mfence();
            uint64_t t1 = rdtscp();
            uint64_t sample_cycles = t1 - t0;

            total_cycles += sample_cycles;
            total_accesses++;

            if (timeseries_bin_ns > 0 && timeseries_cycles != NULL) {
                uint64_t elapsed_cycles = t1 - start_cycles;
                uint64_t elapsed_ns = (uint64_t)((double)elapsed_cycles * ns_per_cycle);
                uint64_t bin = elapsed_ns / timeseries_bin_ns;

                if (bin < timeseries_bin_count) {
                    timeseries_cycles[bin] += sample_cycles;
                    timeseries_samples[bin]++;
                }
            }

            if (collect_percentiles &&
                append_latency_sample(&latency_samples,
                                      &latency_sample_count,
                                      &latency_sample_capacity,
                                      sample_cycles) != 0) {
                fprintf(stderr,
                        "[latency] WARNING: failed to grow latency sample buffer; disabling p90/p95/p99 collection\n");
                free(latency_samples);
                latency_samples = NULL;
                latency_sample_count = 0;
                latency_sample_capacity = 0;
                collect_percentiles = 0;
            }

            pos = chase[pos];
        }
        msleep((unsigned int)sleep_ms);
    }

    if (total_accesses > 0)
        ctx->latency_ns_avg = ((double)total_cycles * ns_per_cycle) / (double)total_accesses;
    else
        ctx->latency_ns_avg = 0.0;
    ctx->latency_ns_p90 = 0.0;
    ctx->latency_ns_p95 = 0.0;
    ctx->latency_ns_p99 = 0.0;
    ctx->total_accesses = total_accesses;
    ctx->percentiles_valid = 0;

    if (collect_percentiles && latency_sample_count > 0) {
        qsort(latency_samples,
              (size_t)latency_sample_count,
              sizeof(*latency_samples),
              cmp_u64);
        ctx->latency_ns_p90 =
            (double)percentile_nearest_rank(latency_samples, latency_sample_count, 90, 100) *
            ns_per_cycle;
        ctx->latency_ns_p95 =
            (double)percentile_nearest_rank(latency_samples, latency_sample_count, 95, 100) *
            ns_per_cycle;
        ctx->latency_ns_p99 =
            (double)percentile_nearest_rank(latency_samples, latency_sample_count, 99, 100) *
            ns_per_cycle;
        ctx->percentiles_valid = 1;
    }

    if (timeseries_bin_ns > 0 && timeseries_out != NULL)
        write_latency_timeseries_csv(timeseries_out,
                                     timeseries_bin_ns,
                                     timeseries_cycles,
                                     timeseries_samples,
                                     timeseries_bin_count,
                                     ns_per_cycle);

    free(latency_samples);
    free(timeseries_cycles);
    free(timeseries_samples);

    return NULL;
}

/* ------------------------------------------------------------------ */
/* Bandwidth thread: traffic generator (seq/random/chase)             */
/* ------------------------------------------------------------------ */
static inline void cpu_relax_pause(void)
{
    asm volatile("pause" ::: "memory");
}

static int bw_burst_phase_is_on(uint64_t now_ns,
                                uint64_t start_ns,
                                uint64_t burst_ns,
                                uint64_t idle_ns)
{
    uint64_t period_ns;
    uint64_t phase_ns;

    if (burst_ns == 0 || idle_ns == 0)
        return 1;

    period_ns = burst_ns + idle_ns;
    if (period_ns == 0)
        return 1;

    phase_ns = (now_ns - start_ns) % period_ns;
    return phase_ns < burst_ns;
}

static int bw_thread_is_active(uint64_t now_ns,
                               uint64_t start_ns,
                               uint64_t burst_ns,
                               uint64_t idle_ns,
                               int pulse_thread,
                               uint64_t pulse_start_ns,
                               uint64_t pulse_ns)
{
    uint64_t elapsed_ns = now_ns - start_ns;

    if (burst_ns != 0 || idle_ns != 0)
        return bw_burst_phase_is_on(now_ns, start_ns, burst_ns, idle_ns);

    if (!pulse_thread)
        return 1;

    return elapsed_ns >= pulse_start_ns &&
           elapsed_ns < pulse_start_ns + pulse_ns;
}

static void *bandwidth_thread_common(void *arg, int thread_rw_mode)
{
    bandwidth_ctx_t *ctx = (bandwidth_ctx_t *)arg;

    if (pin_to_core(ctx->core_id) != 0) {
        fprintf(stderr, "[bw-%d] WARNING: failed to pin to core %d: %s\n",
                ctx->core_id, ctx->core_id, strerror(errno));
    }

    uint64_t bw_ch_offset = (ctx->stride >= 128 && ctx->mem_channel == 1) ? 64ULL : 0ULL;
    uint8_t *base = (uint8_t *)((uint64_t)ctx->buf + bw_ch_offset);
    uint64_t *chase = ctx->chase_idx;
    int access_pattern = ctx->access_pattern;
    uint64_t count = (bw_ch_offset == 64ULL) ? (ctx->count - 1) : ctx->count;
    uint64_t stride = ctx->stride;
    uint64_t duration_ns = ctx->duration_ns;
    int sleep_ms = ctx->sleep_ms;
    int seq_unroll = ctx->seq_unroll;
    int chase_lanes = ctx->chase_lanes;
    uint64_t burst_ns = ctx->burst_ns;
    uint64_t idle_ns = ctx->idle_ns;
    int pulse_thread = ctx->pulse_thread;
    uint64_t pulse_start_ns = ctx->pulse_start_ns;
    uint64_t pulse_ns = ctx->pulse_ns;
    uint64_t chase_lane_count = 0;
    uint64_t total_bytes = 0;
    uint64_t stream_pos = 0;
    uint64_t random_pos = 0;
    uintptr_t chase_pos[MAX_BW_CHASE_LANES];

    if (seq_unroll < 1)
        seq_unroll = 1;
    if (chase_lanes < 1)
        chase_lanes = 1;
    if (chase_lanes > MAX_BW_CHASE_LANES)
        chase_lanes = MAX_BW_CHASE_LANES;

    if (access_pattern == ACCESS_CHASE) {
        chase_lane_count = count / (uint64_t)chase_lanes;
        for (int lane = 0; lane < chase_lanes; lane++)
            chase_pos[lane] = (uintptr_t)(base + (uint64_t)lane * chase_lane_count * stride);
    }

    if (ctx->start_barrier) {
        int barrier_ret = pthread_barrier_wait(ctx->start_barrier);
        if (barrier_ret != 0 && barrier_ret != PTHREAD_BARRIER_SERIAL_THREAD) {
            fprintf(stderr, "[bw-%d] ERROR: pthread_barrier_wait failed: %d\n",
                    ctx->core_id, barrier_ret);
            return NULL;
        }
    }

    uint64_t start_ns = gettime_ns();

    while (!g_stop) {
        uint64_t now_ns = gettime_ns();
        if (now_ns - start_ns >= duration_ns)
            break;

        uint64_t loop_accesses = 0;

        if (access_pattern == ACCESS_CHASE) {
            for (uint64_t i = 0; i < chase_lane_count && !g_stop;) {
                uint64_t access_now_ns = gettime_ns();
                if (access_now_ns - start_ns >= duration_ns)
                    break;
                if (!bw_thread_is_active(access_now_ns,
                                         start_ns,
                                         burst_ns,
                                         idle_ns,
                                         pulse_thread,
                                         pulse_start_ns,
                                         pulse_ns)) {
                    cpu_relax_pause();
                    continue;
                }
                chase_load_unrolled(chase_pos, chase_lanes);
                i++;
                loop_accesses += (uint64_t)chase_lanes;
            }
        } else {
            for (uint64_t i = 0; i < count && !g_stop;) {
                uint64_t access_now_ns = gettime_ns();
                if (access_now_ns - start_ns >= duration_ns)
                    break;
                if (!bw_thread_is_active(access_now_ns,
                                         start_ns,
                                         burst_ns,
                                         idle_ns,
                                         pulse_thread,
                                         pulse_start_ns,
                                         pulse_ns)) {
                    cpu_relax_pause();
                    continue;
                }

                if (access_pattern == ACCESS_SEQUENTIAL &&
                    thread_rw_mode == RW_READ &&
                    seq_unroll > 1) {
                    uint64_t remaining = count - i;

                    if (remaining < (uint64_t)seq_unroll)
                        goto scalar_access;

                    seq_read_unrolled(base, stream_pos, stride, seq_unroll);
                    stream_pos += (uint64_t)seq_unroll;
                    if (stream_pos >= count)
                        stream_pos -= count;
                    i += (uint64_t)seq_unroll;
                    loop_accesses += (uint64_t)seq_unroll;
                    continue;
                }

scalar_access:
                uint64_t idx;
                if (access_pattern == ACCESS_RANDOM) {
                    idx = random_pos;
                    random_pos = chase[random_pos];
                } else {
                    idx = stream_pos;
                    stream_pos++;
                    if (stream_pos == count)
                        stream_pos = 0;
                }
                uint8_t *addr = base + idx * stride;

                if (thread_rw_mode == RW_READ) {
                    BW_LOAD(addr);
                } else if (thread_rw_mode == RW_WRITE) {
                    BW_STORE(addr);
                } else if (thread_rw_mode == RW_NTWRITE) {
                    BW_NT_STORE(addr);
                } else if (thread_rw_mode == RW_CLFLUSH) {
                    BW_CLFLUSH(addr);
                } else { /* RW_CLWB */
                    BW_CLWB(addr);
                }

                i++;
                loop_accesses++;
            }
        }

        if (thread_rw_mode == RW_NTWRITE ||
            thread_rw_mode == RW_CLFLUSH ||
            thread_rw_mode == RW_CLWB)
            sfence();
        total_bytes += loop_accesses * DEFAULT_BLOCK_SIZE;

        msleep((unsigned int)sleep_ms);
    }

    ctx->total_bytes = total_bytes;
    return NULL;
}

static void *bandwidth_thread_read(void *arg)
{
    return bandwidth_thread_common(arg, RW_READ);
}

static void *bandwidth_thread_write(void *arg)
{
    return bandwidth_thread_common(arg, RW_WRITE);
}

static void *bandwidth_thread_ntwrite(void *arg)
{
    return bandwidth_thread_common(arg, RW_NTWRITE);
}

static void *bandwidth_thread_clflush(void *arg)
{
    return bandwidth_thread_common(arg, RW_CLFLUSH);
}

static void *bandwidth_thread_clwb(void *arg)
{
    return bandwidth_thread_common(arg, RW_CLWB);
}

/* ------------------------------------------------------------------ */
/* Main                                                               */
/* ------------------------------------------------------------------ */
int main(int argc, char *argv[])
{
    int bw_threads_num    = DEFAULT_BW_THREADS;
    int lat_core          = DEFAULT_LAT_CORE;
    int lat_node          = DEFAULT_LAT_NODE;
    int bw_node           = DEFAULT_BW_NODE;
    uint64_t lat_stride   = DEFAULT_LAT_STRIDE;
    uint64_t bw_stride    = DEFAULT_BW_STRIDE;
    int lat_mem_channel   = DEFAULT_MEM_CHANNEL;
    int bw_mem_channel    = DEFAULT_MEM_CHANNEL;
    int lat_pattern       = ACCESS_SEQUENTIAL;
    int bw_pattern        = ACCESS_SEQUENTIAL;
    int lat_rw            = RW_READ;
    int bw_rw             = RW_READ;
    int lat_sleep_ms      = DEFAULT_LAT_SLEEP_MS;
    int bw_sleep_ms       = DEFAULT_BW_SLEEP_MS;
    int bw_seq_unroll     = DEFAULT_BW_SEQ_UNROLL;
    int bw_chase_lanes    = DEFAULT_BW_CHASE_LANES;
    int bw_burst_us       = DEFAULT_BW_BURST_US;
    int bw_idle_us        = DEFAULT_BW_IDLE_US;
    int bw_pulse_threads  = DEFAULT_BW_PULSE_THREADS;
    int bw_pulse_start_us = DEFAULT_BW_PULSE_START_US;
    int bw_pulse_us       = DEFAULT_BW_PULSE_US;
    int lat_timeseries_us = DEFAULT_LAT_TIMESERIES_US;
    const char *lat_timeseries_out = NULL;
    int lat_collect_percentiles = 0;
    int duration_s        = DEFAULT_DURATION_S;
    uint64_t buf_size_mb  = DEFAULT_BUF_SIZE_MB;

    int bw_cores_explicit = 0;
    int bw_threads_set = 0;
    int bw_cores[256];
    memset(bw_cores, -1, sizeof(bw_cores));

    enum {
        OPT_BW_SEQ_UNROLL = 1000,
        OPT_BW_CHASE_LANES,
        OPT_BW_BURST_US,
        OPT_BW_IDLE_US,
        OPT_BW_PULSE_THREADS,
        OPT_BW_PULSE_START_US,
        OPT_BW_PULSE_US,
        OPT_LAT_TIMESERIES_US,
        OPT_LAT_TIMESERIES_OUT
    };

    static struct option long_opts[] = {
        {"bw-threads",   required_argument, NULL, 'b'},
        {"lat-core",     required_argument, NULL, 'l'},
        {"bw-cores",     required_argument, NULL, 'B'},
        {"lat-node",     required_argument, NULL, 'n'},
        {"bw-node",      required_argument, NULL, 'N'},
        {"lat-stride",   required_argument, NULL, 's'},
        {"bw-stride",    required_argument, NULL, 'S'},
        {"lat-msleep",   required_argument, NULL, 'x'},
        {"bw-msleep",    required_argument, NULL, 'X'},
        {"lat-mem-channel", required_argument, NULL, 'c'},
        {"bw-mem-channel",  required_argument, NULL, 'C'},
        {"lat-pattern",  required_argument, NULL, 'p'},
        {"bw-pattern",   required_argument, NULL, 'P'},
        {"lat-rw",       required_argument, NULL, 'r'},
        {"bw-rw",        required_argument, NULL, 'R'},
        {"bw-seq-unroll", required_argument, NULL, OPT_BW_SEQ_UNROLL},
        {"bw-chase-lanes", required_argument, NULL, OPT_BW_CHASE_LANES},
        {"bw-burst-us", required_argument, NULL, OPT_BW_BURST_US},
        {"bw-idle-us", required_argument, NULL, OPT_BW_IDLE_US},
        {"bw-pulse-threads", required_argument, NULL, OPT_BW_PULSE_THREADS},
        {"bw-pulse-start-us", required_argument, NULL, OPT_BW_PULSE_START_US},
        {"bw-pulse-us", required_argument, NULL, OPT_BW_PULSE_US},
        {"lat-timeseries-us", required_argument, NULL, OPT_LAT_TIMESERIES_US},
        {"lat-timeseries-out", required_argument, NULL, OPT_LAT_TIMESERIES_OUT},
        {"lat-percentiles", no_argument,    NULL, 'q'},
        {"duration",     required_argument, NULL, 't'},
        {"buf-size",     required_argument, NULL, 'm'},
        {"help",         no_argument,       NULL, 'h'},
        {NULL, 0, NULL, 0}
    };

    int opt;
    while ((opt = getopt_long(argc, argv, "b:l:B:n:N:s:S:x:X:c:C:p:P:r:R:qt:m:h", long_opts, NULL)) != -1) {
        switch (opt) {
        case 'b':
            bw_threads_num = atoi(optarg);
            bw_threads_set = 1;
            break;
        case 'l':
            lat_core = atoi(optarg);
            break;
        case 'B': {
            int n = parse_int_list(optarg, bw_cores, 256);
            if (n <= 0) {
                fprintf(stderr, "Error: invalid --bw-cores list\n");
                return 1;
            }
            bw_cores_explicit = n;
            break;
        }
        case 'n':
            lat_node = atoi(optarg);
            break;
        case 'N':
            bw_node = atoi(optarg);
            break;
        case 's':
            lat_stride = (uint64_t)atoll(optarg);
            break;
        case 'S':
            bw_stride = (uint64_t)atoll(optarg);
            break;
        case 'x':
            lat_sleep_ms = atoi(optarg);
            break;
        case 'X':
            bw_sleep_ms = atoi(optarg);
            break;
        case 'c':
            lat_mem_channel = atoi(optarg);
            break;
        case 'C':
            bw_mem_channel = atoi(optarg);
            break;
        case 'p':
            if (strcmp(optarg, "rand") == 0 || strcmp(optarg, "random") == 0)
                lat_pattern = ACCESS_RANDOM;
            else
                lat_pattern = ACCESS_SEQUENTIAL;
            break;
        case 'P':
            if (strcmp(optarg, "rand") == 0 || strcmp(optarg, "random") == 0)
                bw_pattern = ACCESS_RANDOM;
            else if (strcmp(optarg, "chase") == 0 || strcmp(optarg, "ptrchase") == 0 ||
                     strcmp(optarg, "pointer-chase") == 0)
                bw_pattern = ACCESS_CHASE;
            else
                bw_pattern = ACCESS_SEQUENTIAL;
            break;
        case 'r':
            if (strcmp(optarg, "write") == 0)
                lat_rw = RW_WRITE;
            else if (strcmp(optarg, "readwrite") == 0 || strcmp(optarg, "rw") == 0)
                lat_rw = RW_READWRITE;
            else if (strcmp(optarg, "ntwrite") == 0 || strcmp(optarg, "ntw") == 0)
                lat_rw = RW_NTWRITE;
            else if (strcmp(optarg, "readntwrite") == 0 || strcmp(optarg, "rntw") == 0)
                lat_rw = RW_READNTWRITE;
            else
                lat_rw = RW_READ;
            break;
        case 'R':
            if (strcmp(optarg, "write") == 0)
                bw_rw = RW_WRITE;
            else if (strcmp(optarg, "readwrite") == 0 || strcmp(optarg, "rw") == 0)
                bw_rw = RW_READWRITE;
            else if (strcmp(optarg, "ntwrite") == 0 || strcmp(optarg, "ntw") == 0)
                bw_rw = RW_NTWRITE;
            else if (strcmp(optarg, "clflush") == 0 ||
                     strcmp(optarg, "clf") == 0 ||
                     strcmp(optarg, "flush") == 0)
                bw_rw = RW_CLFLUSH;
            else if (strcmp(optarg, "clwb") == 0 ||
                     strcmp(optarg, "cwb") == 0 ||
                     strcmp(optarg, "writeback") == 0)
                bw_rw = RW_CLWB;
            else if (strcmp(optarg, "readntwrite") == 0 || strcmp(optarg, "rntw") == 0)
                bw_rw = RW_READNTWRITE;
            else
                bw_rw = RW_READ;
            break;
        case OPT_BW_SEQ_UNROLL:
            bw_seq_unroll = atoi(optarg);
            break;
        case OPT_BW_CHASE_LANES:
            bw_chase_lanes = atoi(optarg);
            break;
        case OPT_BW_BURST_US:
            bw_burst_us = atoi(optarg);
            break;
        case OPT_BW_IDLE_US:
            bw_idle_us = atoi(optarg);
            break;
        case OPT_BW_PULSE_THREADS:
            bw_pulse_threads = atoi(optarg);
            break;
        case OPT_BW_PULSE_START_US:
            bw_pulse_start_us = atoi(optarg);
            break;
        case OPT_BW_PULSE_US:
            bw_pulse_us = atoi(optarg);
            break;
        case OPT_LAT_TIMESERIES_US:
            lat_timeseries_us = atoi(optarg);
            break;
        case OPT_LAT_TIMESERIES_OUT:
            lat_timeseries_out = optarg;
            break;
        case 'q':
            lat_collect_percentiles = 1;
            break;
        case 't':
            duration_s = atoi(optarg);
            break;
        case 'm':
            buf_size_mb = (uint64_t)atoll(optarg);
            break;
        case 'h':
        default:
            usage(argv[0]);
            return (opt == 'h') ? 0 : 1;
        }
    }

    /* If explicit core list is provided, infer thread count from it. */
    if (bw_cores_explicit > 0) {
        if (bw_threads_set && bw_threads_num != bw_cores_explicit) {
            fprintf(stderr,
                    "Warning: ignoring --bw-threads=%d and using %d threads inferred from --bw-cores\n",
                    bw_threads_num, bw_cores_explicit);
        }
        bw_threads_num = bw_cores_explicit;
    }

    /* Validate */
    if (bw_threads_num < 0 || bw_threads_num > 256) {
        fprintf(stderr, "Error: bandwidth thread count must be 0-256\n");
        return 1;
    }
    if (lat_stride < DEFAULT_BLOCK_SIZE) {
        fprintf(stderr, "Error: latency stride must be >= %d bytes\n", DEFAULT_BLOCK_SIZE);
        return 1;
    }
    if (bw_stride < DEFAULT_BLOCK_SIZE) {
        fprintf(stderr, "Error: bandwidth stride must be >= %d bytes\n", DEFAULT_BLOCK_SIZE);
        return 1;
    }
    if (lat_mem_channel != 0 && lat_mem_channel != 1) {
        fprintf(stderr, "Error: latency mem channel must be 0 or 1\n");
        return 1;
    }
    if (bw_mem_channel != 0 && bw_mem_channel != 1) {
        fprintf(stderr, "Error: bandwidth mem channel must be 0 or 1\n");
        return 1;
    }
    if (lat_sleep_ms < 0) {
        fprintf(stderr, "Error: latency msleep must be >= 0\n");
        return 1;
    }
    if (bw_sleep_ms < 0) {
        fprintf(stderr, "Error: bandwidth msleep must be >= 0\n");
        return 1;
    }
    if (bw_burst_us < 0) {
        fprintf(stderr, "Error: --bw-burst-us must be >= 0\n");
        return 1;
    }
    if (bw_idle_us < 0) {
        fprintf(stderr, "Error: --bw-idle-us must be >= 0\n");
        return 1;
    }
    if ((bw_burst_us == 0) != (bw_idle_us == 0)) {
        fprintf(stderr,
                "Error: --bw-burst-us and --bw-idle-us must be both zero or both nonzero\n");
        return 1;
    }
    if (bw_pulse_threads < 0) {
        fprintf(stderr, "Error: --bw-pulse-threads must be >= 0\n");
        return 1;
    }
    if (bw_pulse_start_us < 0) {
        fprintf(stderr, "Error: --bw-pulse-start-us must be >= 0\n");
        return 1;
    }
    if (bw_pulse_us < 0) {
        fprintf(stderr, "Error: --bw-pulse-us must be >= 0\n");
        return 1;
    }
    int pulse_mode = (bw_pulse_threads > 0 ||
                      bw_pulse_start_us > 0 ||
                      bw_pulse_us > 0);
    if (pulse_mode &&
        (bw_pulse_threads <= 0 || bw_pulse_start_us <= 0 || bw_pulse_us <= 0)) {
        fprintf(stderr,
                "Error: pulse mode requires --bw-pulse-threads, --bw-pulse-start-us, and --bw-pulse-us to all be nonzero\n");
        return 1;
    }
    if (pulse_mode && (bw_burst_us > 0 || bw_idle_us > 0)) {
        fprintf(stderr,
                "Error: pulse mode cannot be combined with periodic --bw-burst-us/--bw-idle-us\n");
        return 1;
    }
    if (pulse_mode && bw_pulse_threads > bw_threads_num) {
        fprintf(stderr,
                "Error: --bw-pulse-threads cannot exceed total bandwidth threads\n");
        return 1;
    }
    if (pulse_mode &&
        ((uint64_t)bw_pulse_start_us + (uint64_t)bw_pulse_us >
         (uint64_t)duration_s * 1000000ULL)) {
        fprintf(stderr,
                "Error: pulse window must fit within --duration\n");
        return 1;
    }
    if (lat_timeseries_us < 0) {
        fprintf(stderr, "Error: --lat-timeseries-us must be >= 0\n");
        return 1;
    }
    if (lat_timeseries_us > 0 && lat_timeseries_out == NULL) {
        fprintf(stderr,
                "Error: --lat-timeseries-us requires --lat-timeseries-out <path>\n");
        return 1;
    }
    if (lat_timeseries_us == 0 && lat_timeseries_out != NULL) {
        fprintf(stderr,
                "Error: --lat-timeseries-out requires --lat-timeseries-us <N>\n");
        return 1;
    }
    if (!is_supported_seq_unroll(bw_seq_unroll)) {
        fprintf(stderr, "Error: --bw-seq-unroll must be one of 1,2,4,8,16\n");
        return 1;
    }
    if (!is_supported_chase_lanes(bw_chase_lanes)) {
        fprintf(stderr, "Error: --bw-chase-lanes must be one of 1,2,4,8,16\n");
        return 1;
    }
    if (bw_seq_unroll > 1 &&
        (bw_pattern != ACCESS_SEQUENTIAL || bw_rw != RW_READ)) {
        fprintf(stderr,
                "Error: --bw-seq-unroll > 1 is supported only for --bw-pattern seq --bw-rw read\n");
        return 1;
    }
    if (bw_chase_lanes > 1 && bw_pattern != ACCESS_CHASE) {
        fprintf(stderr,
                "Error: --bw-chase-lanes > 1 is supported only for --bw-pattern chase\n");
        return 1;
    }
    if (bw_pattern == ACCESS_CHASE && bw_rw != RW_READ) {
        fprintf(stderr, "Error: --bw-pattern chase is read-only; use --bw-rw read\n");
        return 1;
    }

    /* Assign default bandwidth cores if not explicitly given */
    if (bw_cores_explicit == 0) {
        for (int i = 0; i < bw_threads_num; i++)
            bw_cores[i] = lat_core + 1 + i;
    }

    /* Check NUMA availability */
    if (numa_available() < 0) {
        fprintf(stderr, "Error: NUMA is not available on this system\n");
        return 1;
    }

    signal(SIGINT, sig_handler);

    uint64_t buf_size = buf_size_mb << 20;
    uint64_t lat_count = buf_size / lat_stride;
    uint64_t bw_count  = buf_size / bw_stride;
    uint64_t bw_ch_offset_main = (bw_stride >= 128 && bw_mem_channel == 1) ? 64ULL : 0ULL;
    uint64_t bw_effective_count = (bw_ch_offset_main == 64ULL && bw_count > 0) ?
                                  (bw_count - 1) : bw_count;
    uint64_t bw_chase_lane_count = (bw_chase_lanes > 0) ?
                                   (bw_effective_count / (uint64_t)bw_chase_lanes) : 0;
    uint64_t bw_chase_used_count = bw_chase_lane_count * (uint64_t)bw_chase_lanes;
    uint64_t duration_ns = (uint64_t)duration_s * 1000000000ULL;
    uint64_t bw_burst_ns = (uint64_t)bw_burst_us * 1000ULL;
    uint64_t bw_idle_ns = (uint64_t)bw_idle_us * 1000ULL;
    uint64_t bw_pulse_start_ns = (uint64_t)bw_pulse_start_us * 1000ULL;
    uint64_t bw_pulse_ns = (uint64_t)bw_pulse_us * 1000ULL;
    uint64_t lat_timeseries_bin_ns = (uint64_t)lat_timeseries_us * 1000ULL;
    int burst_mode = (bw_burst_us > 0 && bw_idle_us > 0);

    if (bw_threads_num > 0 && bw_effective_count == 0) {
        fprintf(stderr, "Error: bandwidth buffer is too small for the selected stride/channel\n");
        return 1;
    }
    if (bw_threads_num > 0 && bw_pattern == ACCESS_CHASE && bw_chase_lane_count == 0) {
        fprintf(stderr, "Error: bandwidth buffer is too small for --bw-chase-lanes=%d\n",
                bw_chase_lanes);
        return 1;
    }

    /* Print configuration */
    printf("=== Bandwidth-Latency Test Configuration ===\n");
    printf("  Bandwidth threads  : %d\n", bw_threads_num);
    printf("  Latency core       : %d\n", lat_core);
    printf("  Bandwidth cores    : ");
    for (int i = 0; i < bw_threads_num; i++)
        printf("%d%s", bw_cores[i], (i < bw_threads_num - 1) ? "," : "");
    printf("\n");
    printf("  Latency NUMA node  : %d\n", lat_node);
    printf("  Bandwidth NUMA node: %d\n", bw_node);
    printf("  Latency stride     : %lu bytes\n", lat_stride);
    printf("  Bandwidth stride   : %lu bytes\n", bw_stride);
    printf("  Latency msleep     : %d ms\n", lat_sleep_ms);
    printf("  Bandwidth msleep   : %d ms\n", bw_sleep_ms);
    printf("  Latency channel    : %d (%s)\n",
           lat_mem_channel, lat_stride >= 128 ? "active" : "ignored, stride < 128");
    printf("  Bandwidth channel  : %d (%s)\n",
           bw_mem_channel, bw_stride >= 128 ? "active" : "ignored, stride < 128");
    printf("  Latency pattern    : %s\n", access_pattern_to_str(lat_pattern));
    printf("  Bandwidth pattern  : %s\n", access_pattern_to_str(bw_pattern));
    printf("  BW seq unroll      : %d\n", bw_seq_unroll);
    printf("  BW chase lanes     : %d\n", bw_chase_lanes);
    if (burst_mode)
        printf("  BW burst pattern   : %d us ON / %d us OFF\n", bw_burst_us, bw_idle_us);
    else
        printf("  BW burst pattern   : disabled\n");
    if (pulse_mode)
        printf("  BW pulse pattern   : last %d thread(s), start %d us, duration %d us\n",
               bw_pulse_threads, bw_pulse_start_us, bw_pulse_us);
    else
        printf("  BW pulse pattern   : disabled\n");
    printf("  Latency R/W mode   : %s\n", rw_mode_to_str(lat_rw));
    printf("  Bandwidth R/W mode : %s\n", rw_mode_to_str(bw_rw));
    printf("  Latency p95/p99    : %s\n", lat_collect_percentiles ? "enabled" : "disabled");
    if (lat_timeseries_us > 0)
        printf("  Latency time-series: %d us bins -> %s\n",
               lat_timeseries_us, lat_timeseries_out);
    else
        printf("  Latency time-series: disabled\n");
    printf("  Latency ISA path   : %s\n",
#if LAT_AVX512
           "AVX enabled (AVX-512 64B load/store)"
#else
           "AVX disabled (scalar 64-bit load/store)"
#endif
    );
    printf("  Bandwidth ISA path : %s\n",
#if BW_AVX512
           "AVX enabled (AVX-512 64B load/store)"
#else
           "AVX disabled (scalar 64-bit load/store)"
#endif
    );
    // if (lat_rw == RW_NTWRITE || lat_rw == RW_READNTWRITE || bw_rw == RW_NTWRITE || bw_rw == RW_READNTWRITE)
    //     printf("  NT write           : vmovntdq (64B)\n");
    printf("  Buffer size/thread : %lu MB\n", buf_size_mb);
    printf("  Latency chain len  : %lu\n", lat_count);
    printf("  Bandwidth chain len: %lu%s\n",
           bw_effective_count,
           bw_ch_offset_main == 64ULL ? " (channel-offset adjusted)" : "");
    if (bw_pattern == ACCESS_CHASE)
        printf("  BW chase lane len  : %lu lines/lane (%lu active lines)\n",
               bw_chase_lane_count, bw_chase_used_count);
    printf("  Duration           : %d s\n", duration_s);
    printf("============================================\n\n");

    /* ---- Allocate latency buffer & chase index ---- */
    // printf("Allocating latency buffer (%lu MB) on NUMA node %d...\n", buf_size_mb, lat_node);
    void *lat_buf = alloc_on_node(buf_size, lat_node);
    if (!lat_buf) {
        fprintf(stderr, "Error: failed to allocate latency buffer on node %d\n", lat_node);
        return 1;
    }

    uint64_t *lat_chase = (uint64_t *)malloc(sizeof(uint64_t) * lat_count);
    if (!lat_chase) {
        fprintf(stderr, "Error: failed to allocate latency chase index\n");
        numa_free(lat_buf, buf_size);
        return 1;
    }
    // printf("Building latency chase index (%s)...\n",
    //        lat_pattern == ACCESS_SEQUENTIAL ? "sequential" : "random");
    if (build_chasing_index(lat_chase, lat_count, lat_pattern) != 0) {
        fprintf(stderr, "Error: failed to build latency chase index\n");
        free(lat_chase);
        numa_free(lat_buf, buf_size);
        return 1;
    }

    /* ---- Allocate bandwidth buffers & chase indices ---- */
    void **bw_bufs = NULL;
    uint64_t **bw_chases = NULL;
    bandwidth_ctx_t *bw_ctxs = NULL;
    pthread_t *bw_tids = NULL;
    pthread_barrier_t start_barrier;
    int barrier_inited = 0;

    if (bw_threads_num > 0) {
        bw_bufs   = calloc(bw_threads_num, sizeof(void *));
        bw_chases = calloc(bw_threads_num, sizeof(uint64_t *));
        bw_ctxs   = calloc(bw_threads_num, sizeof(bandwidth_ctx_t));
        bw_tids   = calloc(bw_threads_num, sizeof(pthread_t));

        if (!bw_bufs || !bw_chases || !bw_ctxs || !bw_tids) {
            fprintf(stderr, "Error: failed to allocate bandwidth thread structures\n");
            return 1;
        }

        // printf("Building bandwidth chase index (%s)...\n",
        //        bw_pattern == ACCESS_SEQUENTIAL ? "sequential" : "random");

        /* Build one shared chase index for bandwidth if all use the same pattern */
        uint64_t bw_chase_index_count =
            (bw_pattern == ACCESS_CHASE) ? bw_chase_lane_count : bw_effective_count;
        uint64_t *bw_chase_shared = (uint64_t *)malloc(sizeof(uint64_t) * bw_chase_index_count);
        if (!bw_chase_shared) {
            fprintf(stderr, "Error: failed to allocate bandwidth chase index\n");
            return 1;
        }
        if (build_chasing_index(bw_chase_shared, bw_chase_index_count, bw_pattern) != 0) {
            fprintf(stderr, "Error: failed to build bandwidth chase index\n");
            return 1;
        }

        for (int i = 0; i < bw_threads_num; i++) {
            // printf("Allocating bandwidth buffer %d (%lu MB) on NUMA node %d...\n",
            //        i, buf_size_mb, bw_node);
            bw_bufs[i] = alloc_on_node(buf_size, bw_node);
            if (!bw_bufs[i]) {
                fprintf(stderr, "Error: failed to allocate bw buffer %d on node %d\n",
                        i, bw_node);
                return 1;
            }
            if (bw_pattern == ACCESS_CHASE &&
                build_pointer_chase_lanes_buffer((uint8_t *)bw_bufs[i] + bw_ch_offset_main,
                                                 bw_effective_count,
                                                 bw_stride,
                                                 bw_chase_lanes,
                                                 bw_chase_shared) != 0) {
                fprintf(stderr, "Error: failed to build pointer-chase buffer %d\n", i);
                return 1;
            }
            bw_chases[i] = bw_chase_shared; /* share the chase index */
        }
    }

    printf("\nStarting test...\n\n");

    if (pthread_barrier_init(&start_barrier, NULL, (unsigned int)(bw_threads_num + 1)) != 0) {
        fprintf(stderr, "Error: failed to initialize start barrier\n");
        return 1;
    }
    barrier_inited = 1;

    /* ---- Launch bandwidth threads first ---- */
    for (int i = 0; i < bw_threads_num; i++) {
        void *(*bw_thread_entry)(void *) = bandwidth_thread_read;
        int thread_rw_mode = RW_READ;

        if (bw_rw == RW_WRITE) {
            bw_thread_entry = bandwidth_thread_write;
            thread_rw_mode = RW_WRITE;
        } else if (bw_rw == RW_NTWRITE) {
            bw_thread_entry = bandwidth_thread_ntwrite;
            thread_rw_mode = RW_NTWRITE;
        } else if (bw_rw == RW_CLFLUSH) {
            bw_thread_entry = bandwidth_thread_clflush;
            thread_rw_mode = RW_CLFLUSH;
        } else if (bw_rw == RW_CLWB) {
            bw_thread_entry = bandwidth_thread_clwb;
            thread_rw_mode = RW_CLWB;
        } else if (bw_rw == RW_READWRITE) {
            if (i & 1) {
                bw_thread_entry = bandwidth_thread_write;
                thread_rw_mode = RW_WRITE;
            } else {
                bw_thread_entry = bandwidth_thread_read;
                thread_rw_mode = RW_READ;
            }
        } else if (bw_rw == RW_READNTWRITE) {
            if (i & 1) {
                bw_thread_entry = bandwidth_thread_ntwrite;
                thread_rw_mode = RW_NTWRITE;
            } else {
                bw_thread_entry = bandwidth_thread_read;
                thread_rw_mode = RW_READ;
            }
        }

        bw_ctxs[i].buf         = bw_bufs[i];
        bw_ctxs[i].chase_idx   = bw_chases[i];
        bw_ctxs[i].access_pattern = bw_pattern;
        bw_ctxs[i].count       = bw_count;
        bw_ctxs[i].stride      = bw_stride;
        bw_ctxs[i].mem_channel = bw_mem_channel;
        // bw_ctxs[i].core_id     = (bw_cores[i] >= 20) ? bw_cores[i] + 1 : bw_cores[i];
        bw_ctxs[i].core_id     = bw_cores[i];
        bw_ctxs[i].duration_ns = duration_ns;
        bw_ctxs[i].sleep_ms    = bw_sleep_ms;
        bw_ctxs[i].rw_mode     = thread_rw_mode;
        bw_ctxs[i].seq_unroll  = bw_seq_unroll;
        bw_ctxs[i].chase_lanes = bw_chase_lanes;
        bw_ctxs[i].burst_ns    = bw_burst_ns;
        bw_ctxs[i].idle_ns     = bw_idle_ns;
        bw_ctxs[i].pulse_thread = pulse_mode && i >= (bw_threads_num - bw_pulse_threads);
        bw_ctxs[i].pulse_start_ns = bw_pulse_start_ns;
        bw_ctxs[i].pulse_ns = bw_pulse_ns;
        bw_ctxs[i].start_barrier = &start_barrier;
        bw_ctxs[i].total_bytes = 0;

        if (pthread_create(&bw_tids[i], NULL, bw_thread_entry, &bw_ctxs[i]) != 0) {
            fprintf(stderr, "Error: failed to create bandwidth thread %d\n", i);
            return 1;
        }
    }

    /* ---- Launch latency thread ---- */
    latency_ctx_t lat_ctx;
    lat_ctx.buf            = lat_buf;
    lat_ctx.chase_idx      = lat_chase;
    lat_ctx.count          = lat_count;
    lat_ctx.stride         = lat_stride;
    lat_ctx.mem_channel    = lat_mem_channel;
    lat_ctx.core_id        = lat_core;
    lat_ctx.duration_ns    = (burst_mode || pulse_mode || lat_timeseries_bin_ns > 0) ?
                             duration_ns : (duration_ns / 2);
    lat_ctx.sleep_ms       = lat_sleep_ms;
    lat_ctx.rw_mode        = lat_rw;
    lat_ctx.collect_percentiles = lat_collect_percentiles;
    lat_ctx.timeseries_bin_ns = lat_timeseries_bin_ns;
    lat_ctx.timeseries_out = lat_timeseries_out;
    lat_ctx.skip_warmup = (burst_mode || pulse_mode || lat_timeseries_bin_ns > 0);
    lat_ctx.start_barrier  = &start_barrier;
    lat_ctx.latency_ns_avg = 0.0;
    lat_ctx.latency_ns_p90 = 0.0;
    lat_ctx.latency_ns_p95 = 0.0;
    lat_ctx.latency_ns_p99 = 0.0;
    lat_ctx.total_accesses = 0;
    lat_ctx.percentiles_valid = 0;

    pthread_t lat_tid;
    if (pthread_create(&lat_tid, NULL, latency_thread_fn, &lat_ctx) != 0) {
        fprintf(stderr, "Error: failed to create latency thread\n");
        return 1;
    }

    /* ---- Wait for all threads ---- */
    pthread_join(lat_tid, NULL);
    for (int i = 0; i < bw_threads_num; i++)
        pthread_join(bw_tids[i], NULL);

    /* ---- Print results ---- */
    printf("\n=== Results ===\n");
    printf("  Latency (avg)       : %.2f ns  (total accesses: %lu)\n",
           lat_ctx.latency_ns_avg, lat_ctx.total_accesses);
    if (lat_ctx.collect_percentiles && lat_ctx.percentiles_valid) {
        printf("  Latency (p90)       : %.2f ns\n", lat_ctx.latency_ns_p90);
        printf("  Latency (p95)       : %.2f ns\n", lat_ctx.latency_ns_p95);
        printf("  Latency (p99)       : %.2f ns\n", lat_ctx.latency_ns_p99);
    } else if (lat_ctx.collect_percentiles) {
        printf("  Latency (p90)       : N/A\n");
        printf("  Latency (p95)       : N/A\n");
        printf("  Latency (p99)       : N/A\n");
    }
    if (lat_ctx.timeseries_out != NULL)
        printf("  Latency time-series : %s\n", lat_ctx.timeseries_out);

    uint64_t total_bw_bytes = 0;
    for (int i = 0; i < bw_threads_num; i++) {
        double bw_mb = (double)bw_ctxs[i].total_bytes / (1024.0 * 1024.0);
        double bw_mbps = bw_mb / (double)duration_s;
        printf("  BW thread %2d (core %3d, mode %-7s): %.2f MB/s  (%.2f MB total)\n",
               i, bw_cores[i], rw_mode_to_str(bw_ctxs[i].rw_mode), bw_mbps, bw_mb);
        total_bw_bytes += bw_ctxs[i].total_bytes;
    }

    if (bw_threads_num > 0) {
        double total_bw_mb = (double)total_bw_bytes / (1024.0 * 1024.0);
        double total_bw_mbps = total_bw_mb / (double)duration_s;
        printf("  BW total             : %.2f MB/s  (%.2f MB total)\n",
               total_bw_mbps, total_bw_mb);
    }
    printf("================\n");

    /* Summary line (easy to parse) */
    double total_bw_mbps = 0;
    if (bw_threads_num > 0)
        total_bw_mbps = (double)total_bw_bytes / (1024.0 * 1024.0) / (double)duration_s;
    printf("\nSUMMARY: bw_threads=%d, latency=%.2f ns, bandwidth=%.2f MB/s\n",
           bw_threads_num, lat_ctx.latency_ns_avg, total_bw_mbps);
    if (lat_ctx.collect_percentiles && lat_ctx.percentiles_valid) {
        printf("LATENCY_STATS: avg=%.2f ns, p90=%.2f ns, p95=%.2f ns, p99=%.2f ns, accesses=%lu\n",
               lat_ctx.latency_ns_avg,
               lat_ctx.latency_ns_p90,
               lat_ctx.latency_ns_p95,
               lat_ctx.latency_ns_p99,
               lat_ctx.total_accesses);
    } else if (lat_ctx.collect_percentiles) {
        printf("LATENCY_STATS: avg=%.2f ns, p90=N/A, p95=N/A, p99=N/A, accesses=%lu\n",
               lat_ctx.latency_ns_avg,
               lat_ctx.total_accesses);
    }

    /* ---- Cleanup ---- */
    free(lat_chase);
    numa_free(lat_buf, buf_size);

    if (bw_threads_num > 0) {
        /* Free the shared chase index once */
        free(bw_chases[0]);
        for (int i = 0; i < bw_threads_num; i++)
            numa_free(bw_bufs[i], buf_size);
        free(bw_bufs);
        free(bw_chases);
        free(bw_ctxs);
        free(bw_tids);
    }

    if (barrier_inited)
        pthread_barrier_destroy(&start_barrier);

    return 0;
}
