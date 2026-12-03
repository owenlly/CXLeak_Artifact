/**
 * latency.c
 *
 * Latency-only measurement tool. Measures per-access memory latency
 * using pointer chasing with clflush to bypass cache.
 *
 * Based on bandwidth-latency.c with all bandwidth thread logic removed.
 *
 * Usage:
 *   ./latency [options]
 *
 * Build:
 *   make
 */

#define _GNU_SOURCE
#include "latency.h"

#include <errno.h>
#include <getopt.h>
#include <numa.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static _Atomic int g_stop = 0;

static void sig_handler(int sig)
{
    (void)sig;
    g_stop = 1;
}

static int cmp_u64(const void *a, const void *b)
{
    const uint64_t va = *(const uint64_t *)a;
    const uint64_t vb = *(const uint64_t *)b;
    if (va < vb) return -1;
    if (va > vb) return 1;
    return 0;
}

static uint64_t percentile_nearest_rank(const uint64_t *sorted, uint64_t n,
                                        int p_num, int p_den)
{
    uint64_t rank = ((uint64_t)p_num * n + (uint64_t)p_den - 1) / (uint64_t)p_den;
    if (rank < 1) rank = 1;
    if (rank > n) rank = n;
    return sorted[rank - 1];
}

static int append_latency_sample(uint64_t **samples, uint64_t *count,
                                 uint64_t *capacity, uint64_t val)
{
    if (*count == *capacity) {
        uint64_t new_cap = (*capacity == 0) ? 1ULL : (*capacity * 2ULL);
        if (new_cap < *capacity) return -1;
        uint64_t *p = realloc(*samples, new_cap * sizeof(**samples));
        if (!p) return -1;
        *samples = p;
        *capacity = new_cap;
    }
    (*samples)[(*count)++] = val;
    return 0;
}

/* ------------------------------------------------------------------ */
/* Latency thread: pointer-chasing with clflush before each access    */
/* ------------------------------------------------------------------ */
static void *latency_thread_fn(void *arg)
{
    latency_ctx_t *ctx = (latency_ctx_t *)arg;

    if (pin_to_core(ctx->core_id) != 0) {
        fprintf(stderr, "[latency] ERROR: failed to pin to core %d\n", ctx->core_id);
        exit(1);
    }

    uint64_t ch_offset = (ctx->stride >= 128 && ctx->mem_channel == 1) ? 64ULL : 0ULL;
    uint8_t *base = (uint8_t *)((uint64_t)ctx->buf + ch_offset);
    uint64_t *chase = ctx->chase_idx;
    uint64_t count = (ch_offset == 64ULL) ? (ctx->count - 1) : ctx->count;
    uint64_t stride = ctx->stride;
    uint64_t duration_ns = ctx->duration_ns;
    int sleep_ms = ctx->sleep_ms;
    int log_every_rounds = ctx->log_every_rounds;
    int rw_mode = ctx->rw_mode;
    int collect_percentiles = ctx->collect_percentiles;

    /* Calibrate ns/cycle */
    struct timespec ts0, ts1;
    uint64_t c0, c1;
    clock_gettime(CLOCK_MONOTONIC, &ts0);
    c0 = rdtscp();
    usleep(10000);
    c1 = rdtscp();
    clock_gettime(CLOCK_MONOTONIC, &ts1);
    uint64_t dns = (ts1.tv_sec - ts0.tv_sec) * 1000000000ULL +
                   (ts1.tv_nsec - ts0.tv_nsec);
    double ns_per_cycle = (double)dns / (double)(c1 - c0);

    uint64_t total_cycles = 0;
    uint64_t total_accesses = 0;
    uint64_t pos = 0;
    uint64_t *latency_samples = NULL;
    uint64_t sample_count = 0;
    uint64_t sample_capacity = collect_percentiles ? count : 0;

    if (collect_percentiles && sample_capacity > 0) {
        latency_samples = malloc((size_t)sample_capacity * sizeof(*latency_samples));
        if (!latency_samples) {
            fprintf(stderr, "[latency] WARNING: failed to alloc sample buffer; falling back to avg-only\n");
            sample_capacity = 0;
            collect_percentiles = 0;
        }
    }

    uint64_t start_ns = gettime_ns();
    int round = 0;

    while (!g_stop) {
        uint64_t now_ns = gettime_ns();
        if (now_ns - start_ns >= duration_ns)
            break;

        uint64_t round_cycles = 0;
        uint64_t round_accesses = 0;

        uint64_t i;
        for (i = 0; i < count && !g_stop; i++) {
            volatile uint8_t *addr = base + pos * stride;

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
                if (i & 1) LAT_LOAD(addr);
                else       LAT_STORE(addr);
            } else {
                if (i & 1) LAT_LOAD(addr);
                else       LAT_NT_STORE(addr);
            }

            mfence();
            uint64_t t1 = rdtscp();
            uint64_t sample = t1 - t0;

            round_cycles += sample;
            round_accesses++;
            total_cycles += sample;
            total_accesses++;

            if (collect_percentiles &&
                append_latency_sample(&latency_samples, &sample_count,
                                      &sample_capacity, sample) != 0) {
                free(latency_samples);
                latency_samples = NULL;
                sample_count = 0;
                sample_capacity = 0;
                collect_percentiles = 0;
            }

            pos = chase[pos];
        }

        /* Print per-round latency */
        if (round_accesses > 0 &&
            log_every_rounds > 0 &&
            (round % log_every_rounds) == 0) {
            double round_avg_ns = ((double)round_cycles * ns_per_cycle) / (double)round_accesses;
            double elapsed_s = (double)(gettime_ns() - start_ns) / 1e9;
            printf("[%6.1fs] round %3d: avg=%.2f ns  (%lu accesses)\n",
                   elapsed_s, round, round_avg_ns, round_accesses);
            fflush(stdout);
        }
        round++;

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

    if (collect_percentiles && sample_count > 0) {
        qsort(latency_samples, (size_t)sample_count, sizeof(*latency_samples), cmp_u64);
        ctx->latency_ns_p90 = (double)percentile_nearest_rank(latency_samples, sample_count, 90, 100) * ns_per_cycle;
        ctx->latency_ns_p95 = (double)percentile_nearest_rank(latency_samples, sample_count, 95, 100) * ns_per_cycle;
        ctx->latency_ns_p99 = (double)percentile_nearest_rank(latency_samples, sample_count, 99, 100) * ns_per_cycle;
        ctx->percentiles_valid = 1;
    }

    free(latency_samples);
    return NULL;
}

/* ------------------------------------------------------------------ */
/* Main                                                               */
/* ------------------------------------------------------------------ */
int main(int argc, char **argv)
{
    int core          = DEFAULT_CORE;
    int node          = DEFAULT_NODE;
    uint64_t stride   = DEFAULT_STRIDE;
    int duration_s    = DEFAULT_DURATION_S;
    uint64_t buf_mb   = DEFAULT_BUF_SIZE_MB;
    int mem_channel   = DEFAULT_MEM_CHANNEL;
    int pattern       = ACCESS_SEQUENTIAL;
    int rw_mode       = RW_READ;
    int sleep_ms      = DEFAULT_SLEEP_MS;
    int log_every_rounds = 1;
    int percentiles   = 0;

    static struct option long_opts[] = {
        {"core",          required_argument, NULL, 'c'},
        {"node",          required_argument, NULL, 'n'},
        {"stride",        required_argument, NULL, 's'},
        {"duration",      required_argument, NULL, 't'},
        {"buf-size",      required_argument, NULL, 'm'},
        {"mem-channel",   required_argument, NULL, 'C'},
        {"pattern",       required_argument, NULL, 'p'},
        {"rw",            required_argument, NULL, 'r'},
        {"msleep",        required_argument, NULL, 'x'},
        {"log-every",     required_argument, NULL, 'L'},
        {"percentiles",   no_argument,       NULL, 'q'},
        {"help",          no_argument,       NULL, 'h'},
        {NULL, 0, NULL, 0}
    };

    int opt;
    while ((opt = getopt_long(argc, argv, "c:n:s:t:m:C:p:r:x:L:qh", long_opts, NULL)) != -1) {
        switch (opt) {
        case 'c': core = atoi(optarg); break;
        case 'n': node = atoi(optarg); break;
        case 's': stride = (uint64_t)atol(optarg); break;
        case 't': duration_s = atoi(optarg); break;
        case 'm': buf_mb = (uint64_t)atol(optarg); break;
        case 'C': mem_channel = atoi(optarg); break;
        case 'p':
            if (strcmp(optarg, "seq") == 0) pattern = ACCESS_SEQUENTIAL;
            else if (strcmp(optarg, "rand") == 0) pattern = ACCESS_RANDOM;
            else { fprintf(stderr, "Error: invalid pattern\n"); return 1; }
            break;
        case 'r':
            if (strcmp(optarg, "read") == 0)           rw_mode = RW_READ;
            else if (strcmp(optarg, "write") == 0)      rw_mode = RW_WRITE;
            else if (strcmp(optarg, "readwrite") == 0)   rw_mode = RW_READWRITE;
            else if (strcmp(optarg, "ntwrite") == 0)     rw_mode = RW_NTWRITE;
            else if (strcmp(optarg, "readntwrite") == 0) rw_mode = RW_READNTWRITE;
            else { fprintf(stderr, "Error: invalid rw mode\n"); return 1; }
            break;
        case 'x': sleep_ms = atoi(optarg); break;
        case 'L': log_every_rounds = atoi(optarg); break;
        case 'q': percentiles = 1; break;
        case 'h':
        default:
            fprintf(stderr,
                "Usage: %s [options]\n"
                "  -c, --core <id>           CPU core (default: %d)\n"
                "  -n, --node <id>           NUMA node (default: %d)\n"
                "  -s, --stride <bytes>      Stride (default: %d)\n"
                "  -t, --duration <sec>      Duration (default: %d)\n"
                "  -m, --buf-size <MB>       Buffer size (default: %lu)\n"
                "  -C, --mem-channel <0|1>   Memory channel (default: %d)\n"
                "  -p, --pattern <seq|rand>  Access pattern (default: seq)\n"
                "  -r, --rw <mode>           R/W mode: read|write|readwrite|ntwrite|readntwrite (default: read)\n"
                "  -x, --msleep <ms>         Sleep between rounds (default: %d)\n"
                "  -L, --log-every <rounds>  Print one per-round sample every N rounds; 0 disables round logs (default: 1)\n"
                "  -q, --percentiles         Enable p90/p95/p99\n"
                "  -h, --help                Show help\n",
                argv[0], DEFAULT_CORE, DEFAULT_NODE, DEFAULT_STRIDE,
                DEFAULT_DURATION_S, (unsigned long)DEFAULT_BUF_SIZE_MB,
                DEFAULT_MEM_CHANNEL, DEFAULT_SLEEP_MS);
            return opt == 'h' ? 0 : 1;
        }
    }

    if (numa_available() < 0) {
        fprintf(stderr, "Error: NUMA not available\n");
        return 1;
    }

    signal(SIGINT, sig_handler);
    signal(SIGTERM, sig_handler);

    uint64_t buf_size = buf_mb * 1024ULL * 1024ULL;
    uint64_t count = buf_size / stride;
    uint64_t duration_ns = (uint64_t)duration_s * 1000000000ULL;

    printf("=== Latency Test Configuration ===\n");
    printf("  Core             : %d\n", core);
    printf("  NUMA node        : %d\n", node);
    printf("  Stride           : %lu bytes\n", stride);
    printf("  Buffer size      : %lu MB\n", buf_mb);
    printf("  Chain length     : %lu\n", count);
    printf("  Mem channel      : %d\n", mem_channel);
    printf("  Pattern          : %s\n", pattern == ACCESS_SEQUENTIAL ? "sequential" : "random");
    printf("  R/W mode         : %s\n", rw_mode_to_str(rw_mode));
    printf("  Duration         : %d s\n", duration_s);
    printf("  Log every        : %d round(s)\n", log_every_rounds);
    printf("  Percentiles      : %s\n", percentiles ? "enabled" : "disabled");
    printf("==================================\n\n");

    void *buf = alloc_on_node(buf_size, node);
    if (!buf) {
        fprintf(stderr, "Error: failed to allocate %lu MB on node %d\n", buf_mb, node);
        return 1;
    }

    uint64_t *chase = malloc(sizeof(uint64_t) * count);
    if (!chase) {
        fprintf(stderr, "Error: failed to allocate chase index\n");
        return 1;
    }
    build_chasing_index(chase, count, pattern);

    latency_ctx_t ctx = {0};
    ctx.buf = buf;
    ctx.chase_idx = chase;
    ctx.count = count;
    ctx.stride = stride;
    ctx.mem_channel = mem_channel;
    ctx.core_id = core;
    ctx.duration_ns = duration_ns;
    ctx.sleep_ms = sleep_ms;
    ctx.log_every_rounds = log_every_rounds;
    ctx.rw_mode = rw_mode;
    ctx.collect_percentiles = percentiles;

    pthread_t tid;
    if (pthread_create(&tid, NULL, latency_thread_fn, &ctx)) {
        fprintf(stderr, "Failed to create latency thread\n"); return 1;
    }
    pthread_join(tid, NULL);

    /* Print results */
    printf("=== Results ===\n");
    printf("  Latency (avg)  : %.2f ns  (accesses: %lu)\n",
           ctx.latency_ns_avg, ctx.total_accesses);
    if (ctx.collect_percentiles && ctx.percentiles_valid) {
        printf("  Latency (p90)  : %.2f ns\n", ctx.latency_ns_p90);
        printf("  Latency (p95)  : %.2f ns\n", ctx.latency_ns_p95);
        printf("  Latency (p99)  : %.2f ns\n", ctx.latency_ns_p99);
    }
    printf("================\n");
    printf("\nSUMMARY: latency=%.2f ns, accesses=%lu\n",
           ctx.latency_ns_avg, ctx.total_accesses);

    free(chase);
    numa_free(buf, buf_size);
    return 0;
}
