/**
 * bandwidth.c
 *
 * Bandwidth-only measurement tool. Multiple threads generate memory traffic
 * on a specified NUMA node.
 *
 * Based on bandwidth-bandwidth.c with simplified single-batch interface.
 *
 * Usage:
 *   ./bandwidth [options]
 *
 * Build:
 *   make
 */

#define _GNU_SOURCE
#include "bandwidth.h"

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

/* ------------------------------------------------------------------ */
/* Bandwidth thread: streaming traffic (seq or random)                */
/* ------------------------------------------------------------------ */
static void bandwidth_thread_common(bandwidth_ctx_t *ctx)
{
    if (pin_to_core(ctx->core_id) != 0) {
        fprintf(stderr, "[bw] ERROR: failed to pin to core %d\n", ctx->core_id);
        exit(1);
    }

    uint64_t ch_offset = (ctx->stride >= 128 && ctx->mem_channel == 1) ? 64ULL : 0ULL;
    uint8_t *base = (uint8_t *)((uint64_t)ctx->buf + ch_offset);
    uint64_t *chase = ctx->chase_idx;
    uint64_t count = (ch_offset == 64ULL) ? (ctx->count - 1) : ctx->count;
    uint64_t stride = ctx->stride;
    uint64_t duration_ns = ctx->duration_ns;
    int sleep_ms = ctx->sleep_ms;
    int rw_mode = ctx->rw_mode;
    int is_seq = (ctx->access_pattern == ACCESS_SEQUENTIAL);
    uint64_t total_bytes = 0;

    if (ctx->start_barrier) {
        int ret = pthread_barrier_wait(ctx->start_barrier);
        if (ret != 0 && ret != PTHREAD_BARRIER_SERIAL_THREAD) {
            fprintf(stderr, "[bw] ERROR: barrier_wait failed: %d\n", ret);
            return;
        }
    }

    uint64_t start_ns = gettime_ns();
    uint64_t pos = 0;

    while (!g_stop) {
        uint64_t now_ns = gettime_ns();
        if (now_ns - start_ns >= duration_ns)
            break;

        uint64_t i;
        if (is_seq) {
            for (i = 0; i < count && !g_stop; i++) {
                volatile uint8_t *addr = base + i * stride;
                switch (rw_mode) {
                case RW_READ:        BW_LOAD(addr); break;
                case RW_WRITE:       BW_STORE(addr); break;
                case RW_READWRITE:   if (i & 1) BW_LOAD(addr); else BW_STORE(addr); break;
                case RW_NTWRITE:     BW_NT_STORE(addr); break;
                case RW_READNTWRITE: if (i & 1) BW_LOAD(addr); else BW_NT_STORE(addr); break;
                case RW_CLFLUSH:     BW_CLFLUSH(addr); break;
                case RW_CLWB:        BW_CLWB(addr); break;
                }
            }
        } else {
            for (i = 0; i < count && !g_stop; i++) {
                volatile uint8_t *addr = base + pos * stride;
                switch (rw_mode) {
                case RW_READ:        BW_LOAD(addr); break;
                case RW_WRITE:       BW_STORE(addr); break;
                case RW_READWRITE:   if (i & 1) BW_LOAD(addr); else BW_STORE(addr); break;
                case RW_NTWRITE:     BW_NT_STORE(addr); break;
                case RW_READNTWRITE: if (i & 1) BW_LOAD(addr); else BW_NT_STORE(addr); break;
                case RW_CLFLUSH:     BW_CLFLUSH(addr); break;
                case RW_CLWB:        BW_CLWB(addr); break;
                }
                pos = chase[pos];
            }
        }

        if (rw_mode == RW_NTWRITE || rw_mode == RW_READNTWRITE ||
            rw_mode == RW_CLFLUSH || rw_mode == RW_CLWB)
            sfence();

        total_bytes += count * DEFAULT_BLOCK_SIZE;
        msleep((unsigned int)sleep_ms);
    }

    ctx->total_bytes = total_bytes;
}

static void *bandwidth_thread_fn(void *arg)
{
    bandwidth_thread_common((bandwidth_ctx_t *)arg);
    return NULL;
}

/* ------------------------------------------------------------------ */
/* Main                                                               */
/* ------------------------------------------------------------------ */
int main(int argc, char **argv)
{
    int threads_num      = DEFAULT_THREADS;
    int node             = DEFAULT_NODE;
    uint64_t stride      = DEFAULT_STRIDE;
    int duration_s       = DEFAULT_DURATION_S;
    uint64_t buf_mb      = DEFAULT_BUF_SIZE_MB;
    int mem_channel      = DEFAULT_MEM_CHANNEL;
    int pattern          = ACCESS_SEQUENTIAL;
    int rw_mode          = RW_READ;
    int sleep_ms         = DEFAULT_SLEEP_MS;
    int cores[MAX_THREADS];
    int cores_explicit   = 0;
    int cores_count      = 0;

    static struct option long_opts[] = {
        {"threads",       required_argument, NULL, 'b'},
        {"cores",         required_argument, NULL, 'B'},
        {"node",          required_argument, NULL, 'n'},
        {"stride",        required_argument, NULL, 's'},
        {"duration",      required_argument, NULL, 't'},
        {"buf-size",      required_argument, NULL, 'm'},
        {"mem-channel",   required_argument, NULL, 'C'},
        {"pattern",       required_argument, NULL, 'p'},
        {"rw",            required_argument, NULL, 'r'},
        {"msleep",        required_argument, NULL, 'x'},
        {"help",          no_argument,       NULL, 'h'},
        {NULL, 0, NULL, 0}
    };

    int opt;
    while ((opt = getopt_long(argc, argv, "b:B:n:s:t:m:C:p:r:x:h", long_opts, NULL)) != -1) {
        switch (opt) {
        case 'b': threads_num = atoi(optarg); break;
        case 'B':
            cores_count = parse_int_list(optarg, cores, MAX_THREADS);
            if (cores_count < 0) {
                fprintf(stderr, "Error: invalid --cores list\n");
                return 1;
            }
            cores_explicit = 1;
            threads_num = cores_count;
            break;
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
            else if (strcmp(optarg, "clflush") == 0)     rw_mode = RW_CLFLUSH;
            else if (strcmp(optarg, "clwb") == 0)        rw_mode = RW_CLWB;
            else { fprintf(stderr, "Error: invalid rw mode\n"); return 1; }
            break;
        case 'x': sleep_ms = atoi(optarg); break;
        case 'h':
        default:
            fprintf(stderr,
                "Usage: %s [options]\n"
                "  -b, --threads <N>          Thread count (default: %d)\n"
                "  -B, --cores <list>         Core IDs/ranges, e.g. 1-4,8 (overrides -b)\n"
                "  -n, --node <id>            NUMA node (default: %d)\n"
                "  -s, --stride <bytes>       Stride (default: %d)\n"
                "  -t, --duration <sec>       Duration (default: %d)\n"
                "  -m, --buf-size <MB>        Buffer size per thread (default: %lu)\n"
                "  -C, --mem-channel <0|1>    Memory channel (default: %d)\n"
                "  -p, --pattern <seq|rand>   Access pattern (default: seq)\n"
                "  -r, --rw <mode>            R/W mode: read|write|readwrite|ntwrite|readntwrite|clflush|clwb (default: read)\n"
                "  -x, --msleep <ms>          Sleep between rounds (default: %d)\n"
                "  -h, --help                 Show help\n",
                argv[0], DEFAULT_THREADS, DEFAULT_NODE, DEFAULT_STRIDE,
                DEFAULT_DURATION_S, (unsigned long)DEFAULT_BUF_SIZE_MB,
                DEFAULT_MEM_CHANNEL, DEFAULT_SLEEP_MS);
            return opt == 'h' ? 0 : 1;
        }
    }

    if (threads_num <= 0 || threads_num > MAX_THREADS) {
        fprintf(stderr, "Error: threads must be 1-%d\n", MAX_THREADS);
        return 1;
    }

    if (!stride || buf_mb == 0 || buf_mb > 4096 || duration_s <= 0 ||
        stride > buf_mb * 1024ULL * 1024ULL || node < 0 || node > numa_max_node()) return 1;
    /* Default core assignment: 0, 1, 2, ... */
    if (!cores_explicit) {
        for (int i = 0; i < threads_num; i++)
            cores[i] = i;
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

    printf("=== Bandwidth Test Configuration ===\n");
    printf("  Threads          : %d\n", threads_num);
    printf("  NUMA node        : %d\n", node);
    printf("  Cores            : ");
    for (int i = 0; i < threads_num; i++)
        printf("%d%s", cores[i], i < threads_num - 1 ? "," : "");
    printf("\n");
    printf("  Stride           : %lu bytes\n", stride);
    printf("  Buffer size      : %lu MB/thread\n", buf_mb);
    printf("  Chain length     : %lu\n", count);
    printf("  Mem channel      : %d\n", mem_channel);
    printf("  Pattern          : %s\n", pattern == ACCESS_SEQUENTIAL ? "sequential" : "random");
    printf("  R/W mode         : %s\n", rw_mode_to_str(rw_mode));
    printf("  Duration         : %d s\n", duration_s);
    printf("====================================\n\n");

    /* Allocate per-thread buffers and chase indices */
    bandwidth_ctx_t *ctxs = calloc(threads_num, sizeof(bandwidth_ctx_t));
    pthread_t *tids = calloc(threads_num, sizeof(pthread_t));
    void **bufs = calloc(threads_num, sizeof(void *));
    uint64_t **chases = calloc(threads_num, sizeof(uint64_t *));

    pthread_barrier_t barrier;
    pthread_barrier_init(&barrier, NULL, threads_num);

    for (int i = 0; i < threads_num; i++) {
        bufs[i] = alloc_on_node(buf_size, node);
        if (!bufs[i]) {
            fprintf(stderr, "Error: failed to allocate buffer for thread %d\n", i);
            return 1;
        }
        chases[i] = malloc(sizeof(uint64_t) * count);
        if (!chases[i]) {
            fprintf(stderr, "Error: failed to allocate chase index for thread %d\n", i);
            return 1;
        }
        build_chasing_index(chases[i], count, pattern);

        ctxs[i].buf = bufs[i];
        ctxs[i].chase_idx = chases[i];
        ctxs[i].access_pattern = pattern;
        ctxs[i].count = count;
        ctxs[i].stride = stride;
        ctxs[i].mem_channel = mem_channel;
        ctxs[i].core_id = cores[i];
        ctxs[i].duration_ns = duration_ns;
        ctxs[i].sleep_ms = sleep_ms;
        ctxs[i].rw_mode = rw_mode;
        ctxs[i].start_barrier = &barrier;
    }

    /* Launch threads */
    for (int i = 0; i < threads_num; i++)
        if (pthread_create(&tids[i], NULL, bandwidth_thread_fn, &ctxs[i])) {
            fprintf(stderr, "Failed to create bandwidth thread\n"); exit(1);
        }

    for (int i = 0; i < threads_num; i++)
        pthread_join(tids[i], NULL);

    /* Print results */
    printf("=== Results ===\n");
    uint64_t total_bytes = 0;
    for (int i = 0; i < threads_num; i++) {
        double mb = (double)ctxs[i].total_bytes / (1024.0 * 1024.0);
        double mbps = mb / (double)duration_s;
        printf("  Thread %2d (core %3d, mode %-7s): %.2f MB/s  (%.2f MB total)\n",
               i, cores[i], rw_mode_to_str(rw_mode), mbps, mb);
        total_bytes += ctxs[i].total_bytes;
    }
    double total_mb = (double)total_bytes / (1024.0 * 1024.0);
    double total_mbps = total_mb / (double)duration_s;
    printf("  Total            : %.2f MB/s  (%.2f MB)\n", total_mbps, total_mb);
    printf("================\n");
    printf("\nSUMMARY: threads=%d, bandwidth=%.2f MB/s\n", threads_num, total_mbps);

    /* Cleanup */
    for (int i = 0; i < threads_num; i++) {
        numa_free(bufs[i], buf_size);
        free(chases[i]);
    }
    free(ctxs);
    free(tids);
    free(bufs);
    free(chases);
    pthread_barrier_destroy(&barrier);

    return 0;
}
