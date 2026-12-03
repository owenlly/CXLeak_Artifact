#define _GNU_SOURCE

#include "bandwidth-bandwidth.h"

#include <errno.h>
#include <getopt.h>
#include <numa.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static volatile sig_atomic_t g_stop = 0;

static void sig_handler(int sig)
{
    (void)sig;
    g_stop = 1;
}

static int parse_pattern_arg(const char *arg)
{
    if (strcmp(arg, "rand") == 0 || strcmp(arg, "random") == 0)
        return ACCESS_RANDOM;
    return ACCESS_SEQUENTIAL;
}

static int parse_rw_arg(const char *arg)
{
    if (strcmp(arg, "write") == 0)
        return RW_WRITE;
    if (strcmp(arg, "readwrite") == 0 || strcmp(arg, "rw") == 0)
        return RW_READWRITE;
    if (strcmp(arg, "ntwrite") == 0 || strcmp(arg, "ntw") == 0)
        return RW_NTWRITE;
    if (strcmp(arg, "readntwrite") == 0 || strcmp(arg, "rntw") == 0)
        return RW_READNTWRITE;
    if (strcmp(arg, "clflush") == 0 || strcmp(arg, "clf") == 0 || strcmp(arg, "flush") == 0)
        return RW_CLFLUSH;
    if (strcmp(arg, "clwb") == 0 || strcmp(arg, "cwb") == 0 || strcmp(arg, "writeback") == 0)
        return RW_CLWB;
    return RW_READ;
}

static void *bandwidth_thread_common(void *arg, int thread_rw_mode)
{
    bandwidth_ctx_t *ctx = (bandwidth_ctx_t *)arg;
    uint64_t ch_offset;
    uint8_t *base;
    uint64_t usable_count;
    uint64_t total_bytes = 0;
    uint64_t stream_pos = 0;
    uint64_t random_pos = 0;

    int affinity_error = pin_to_core(ctx->core_id);
    if (affinity_error != 0) {
        fprintf(stderr,
                "[%s-%d] ERROR: failed to pin to core %d: %s\n",
                ctx->batch_name,
                ctx->thread_idx,
                ctx->core_id,
                strerror(affinity_error));
        exit(EXIT_FAILURE);
    }

    ch_offset = (ctx->stride >= 128 && ctx->mem_channel == 1) ? 64ULL : 0ULL;
    base = (uint8_t *)((uintptr_t)ctx->buf + ch_offset);
    usable_count = (ch_offset == 64ULL) ? (ctx->count - 1) : ctx->count;

    if (ctx->start_barrier) {
        int barrier_ret = pthread_barrier_wait(ctx->start_barrier);
        if (barrier_ret != 0 && barrier_ret != PTHREAD_BARRIER_SERIAL_THREAD) {
            fprintf(stderr,
                    "[%s-%d] ERROR: pthread_barrier_wait failed: %d\n",
                    ctx->batch_name,
                    ctx->thread_idx,
                    barrier_ret);
            exit(EXIT_FAILURE);
        }
    }

    {
        uint64_t start_ns = gettime_ns();

        while (!g_stop) {
            uint64_t now_ns = gettime_ns();
            if (now_ns - start_ns >= ctx->duration_ns)
                break;

            for (uint64_t i = 0; i < usable_count && !g_stop; i++) {
                uint64_t idx;
                uint8_t *addr;

                if (ctx->access_pattern == ACCESS_RANDOM) {
                    idx = random_pos;
                    random_pos = ctx->chase_idx[random_pos];
                } else {
                    idx = stream_pos;
                    stream_pos++;
                    if (stream_pos == usable_count)
                        stream_pos = 0;
                }

                addr = base + idx * ctx->stride;

                if (thread_rw_mode == RW_READ) {
                    BW_LOAD(addr);
                } else if (thread_rw_mode == RW_WRITE) {
                    BW_STORE(addr);
                } else if (thread_rw_mode == RW_NTWRITE) {
                    BW_NT_STORE(addr);
                } else if (thread_rw_mode == RW_CLFLUSH) {
                    BW_CLFLUSH(addr);
                } else {
                    BW_CLWB(addr);
                }
            }

            if (thread_rw_mode == RW_NTWRITE ||
                thread_rw_mode == RW_CLFLUSH ||
                thread_rw_mode == RW_CLWB)
                sfence();

            total_bytes += usable_count * DEFAULT_BLOCK_SIZE;
            msleep((unsigned int)ctx->sleep_ms);
        }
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

static void *(*select_thread_entry(int batch_rw_mode, int thread_idx))(void *)
{
    if (batch_rw_mode == RW_WRITE)
        return bandwidth_thread_write;
    if (batch_rw_mode == RW_NTWRITE)
        return bandwidth_thread_ntwrite;
    if (batch_rw_mode == RW_CLFLUSH)
        return bandwidth_thread_clflush;
    if (batch_rw_mode == RW_CLWB)
        return bandwidth_thread_clwb;
    if (batch_rw_mode == RW_READWRITE)
        return (thread_idx & 1) ? bandwidth_thread_write : bandwidth_thread_read;
    if (batch_rw_mode == RW_READNTWRITE)
        return (thread_idx & 1) ? bandwidth_thread_ntwrite : bandwidth_thread_read;
    return bandwidth_thread_read;
}

static int select_thread_rw_mode(int batch_rw_mode, int thread_idx)
{
    if (batch_rw_mode == RW_READWRITE)
        return (thread_idx & 1) ? RW_WRITE : RW_READ;
    if (batch_rw_mode == RW_READNTWRITE)
        return (thread_idx & 1) ? RW_NTWRITE : RW_READ;
    return batch_rw_mode;
}

static void init_batch_config(batch_config_t *cfg, const char *name, int batch_id, int default_threads)
{
    cfg->name = name;
    cfg->batch_id = batch_id;
    cfg->threads_num = default_threads;
    cfg->node = DEFAULT_BATCH_NODE;
    cfg->stride = DEFAULT_BATCH_STRIDE;
    cfg->mem_channel = DEFAULT_MEM_CHANNEL;
    cfg->pattern = ACCESS_SEQUENTIAL;
    cfg->rw_mode = RW_READ;
    cfg->sleep_ms = DEFAULT_BATCH_SLEEP_MS;
    cfg->threads_set = 0;
    cfg->cores_explicit = 0;
    memset(cfg->cores, -1, sizeof(cfg->cores));
}

static int finalize_batch_config(batch_config_t *cfg)
{
    if (cfg->cores_explicit > 0) {
        if (cfg->threads_set && cfg->threads_num != cfg->cores_explicit) {
            fprintf(stderr,
                    "Warning: ignoring %s thread count %d and using %d threads inferred from core list\n",
                    cfg->name,
                    cfg->threads_num,
                    cfg->cores_explicit);
        }
        cfg->threads_num = cfg->cores_explicit;
    }

    if (cfg->threads_num < 0 || cfg->threads_num > MAX_BATCH_THREADS) {
        fprintf(stderr, "Error: %s thread count must be 0-%d\n", cfg->name, MAX_BATCH_THREADS);
        return -1;
    }
    if (cfg->stride < DEFAULT_BLOCK_SIZE) {
        fprintf(stderr, "Error: %s stride must be >= %d bytes\n", cfg->name, DEFAULT_BLOCK_SIZE);
        return -1;
    }
    if (cfg->mem_channel != 0 && cfg->mem_channel != 1) {
        fprintf(stderr, "Error: %s mem channel must be 0 or 1\n", cfg->name);
        return -1;
    }
    if (cfg->sleep_ms < 0) {
        fprintf(stderr, "Error: %s msleep must be >= 0\n", cfg->name);
        return -1;
    }

    return 0;
}

static void assign_default_cores(batch_config_t *cfg1, batch_config_t *cfg2)
{
    int next_core = 0;

    if (cfg1->cores_explicit == 0) {
        for (int i = 0; i < cfg1->threads_num; i++)
            cfg1->cores[i] = next_core++;
    }

    if (cfg1->cores_explicit > 0) {
        next_core = 0;
        for (int i = 0; i < cfg1->threads_num; i++) {
            if (cfg1->cores[i] >= next_core)
                next_core = cfg1->cores[i] + 1;
        }
    }

    if (cfg2->cores_explicit == 0) {
        for (int i = 0; i < cfg2->threads_num; i++)
            cfg2->cores[i] = next_core++;
    }
}

static int validate_effective_count(const batch_config_t *cfg, uint64_t count)
{
    uint64_t usable_count = count;

    if (cfg->mem_channel == 1 && cfg->stride >= 128) {
        if (count < 2) {
            fprintf(stderr,
                    "Error: %s requires buffer large enough for at least 2 stride steps when channel=1 and stride>=128\n",
                    cfg->name);
            return -1;
        }
        usable_count = count - 1;
    }

    if (usable_count == 0) {
        fprintf(stderr, "Error: %s has no usable accesses after channel offset\n", cfg->name);
        return -1;
    }

    return 0;
}

enum {
    OPT_BATCH1_THREADS = 1000,
    OPT_BATCH1_CORES,
    OPT_BATCH1_NODE,
    OPT_BATCH1_STRIDE,
    OPT_BATCH1_MSLEEP,
    OPT_BATCH1_MEM_CHANNEL,
    OPT_BATCH1_PATTERN,
    OPT_BATCH1_RW,
    OPT_BATCH2_THREADS,
    OPT_BATCH2_CORES,
    OPT_BATCH2_NODE,
    OPT_BATCH2_STRIDE,
    OPT_BATCH2_MSLEEP,
    OPT_BATCH2_MEM_CHANNEL,
    OPT_BATCH2_PATTERN,
    OPT_BATCH2_RW
};

int main(int argc, char *argv[])
{
    batch_config_t batch1;
    batch_config_t batch2;
    int duration_s = DEFAULT_DURATION_S;
    uint64_t buf_size_mb = DEFAULT_BUF_SIZE_MB;
    uint64_t buf_size;
    uint64_t duration_ns;
    uint64_t batch_counts[2];
    batch_config_t *batches[2];
    void **all_bufs = NULL;
    uint64_t **all_chases = NULL;
    bandwidth_ctx_t *all_ctxs = NULL;
    pthread_t *all_tids = NULL;
    int total_threads = 0;
    int created_threads = 0;
    pthread_barrier_t start_barrier;
    int barrier_inited = 0;
    int opt;

    init_batch_config(&batch1, "batch1", 1, DEFAULT_BATCH1_THREADS);
    init_batch_config(&batch2, "batch2", 2, DEFAULT_BATCH2_THREADS);
    batches[0] = &batch1;
    batches[1] = &batch2;

    {
        static struct option long_opts[] = {
            {"batch1-threads", required_argument, NULL, OPT_BATCH1_THREADS},
            {"batch1-cores", required_argument, NULL, OPT_BATCH1_CORES},
            {"batch1-node", required_argument, NULL, OPT_BATCH1_NODE},
            {"batch1-stride", required_argument, NULL, OPT_BATCH1_STRIDE},
            {"batch1-msleep", required_argument, NULL, OPT_BATCH1_MSLEEP},
            {"batch1-mem-channel", required_argument, NULL, OPT_BATCH1_MEM_CHANNEL},
            {"batch1-pattern", required_argument, NULL, OPT_BATCH1_PATTERN},
            {"batch1-rw", required_argument, NULL, OPT_BATCH1_RW},
            {"batch2-threads", required_argument, NULL, OPT_BATCH2_THREADS},
            {"batch2-cores", required_argument, NULL, OPT_BATCH2_CORES},
            {"batch2-node", required_argument, NULL, OPT_BATCH2_NODE},
            {"batch2-stride", required_argument, NULL, OPT_BATCH2_STRIDE},
            {"batch2-msleep", required_argument, NULL, OPT_BATCH2_MSLEEP},
            {"batch2-mem-channel", required_argument, NULL, OPT_BATCH2_MEM_CHANNEL},
            {"batch2-pattern", required_argument, NULL, OPT_BATCH2_PATTERN},
            {"batch2-rw", required_argument, NULL, OPT_BATCH2_RW},
            {"duration", required_argument, NULL, 't'},
            {"buf-size", required_argument, NULL, 'm'},
            {"help", no_argument, NULL, 'h'},
            {NULL, 0, NULL, 0}
        };

        while ((opt = getopt_long(argc, argv, "t:m:h", long_opts, NULL)) != -1) {
            switch (opt) {
            case OPT_BATCH1_THREADS:
                batch1.threads_num = atoi(optarg);
                batch1.threads_set = 1;
                break;
            case OPT_BATCH1_CORES:
                batch1.cores_explicit = parse_int_list(optarg, batch1.cores, MAX_BATCH_THREADS);
                if (batch1.cores_explicit <= 0) {
                    fprintf(stderr, "Error: invalid --batch1-cores list\n");
                    return 1;
                }
                break;
            case OPT_BATCH1_NODE:
                batch1.node = atoi(optarg);
                break;
            case OPT_BATCH1_STRIDE:
                batch1.stride = (uint64_t)atoll(optarg);
                break;
            case OPT_BATCH1_MSLEEP:
                batch1.sleep_ms = atoi(optarg);
                break;
            case OPT_BATCH1_MEM_CHANNEL:
                batch1.mem_channel = atoi(optarg);
                break;
            case OPT_BATCH1_PATTERN:
                batch1.pattern = parse_pattern_arg(optarg);
                break;
            case OPT_BATCH1_RW:
                batch1.rw_mode = parse_rw_arg(optarg);
                break;
            case OPT_BATCH2_THREADS:
                batch2.threads_num = atoi(optarg);
                batch2.threads_set = 1;
                break;
            case OPT_BATCH2_CORES:
                batch2.cores_explicit = parse_int_list(optarg, batch2.cores, MAX_BATCH_THREADS);
                if (batch2.cores_explicit <= 0) {
                    fprintf(stderr, "Error: invalid --batch2-cores list\n");
                    return 1;
                }
                break;
            case OPT_BATCH2_NODE:
                batch2.node = atoi(optarg);
                break;
            case OPT_BATCH2_STRIDE:
                batch2.stride = (uint64_t)atoll(optarg);
                break;
            case OPT_BATCH2_MSLEEP:
                batch2.sleep_ms = atoi(optarg);
                break;
            case OPT_BATCH2_MEM_CHANNEL:
                batch2.mem_channel = atoi(optarg);
                break;
            case OPT_BATCH2_PATTERN:
                batch2.pattern = parse_pattern_arg(optarg);
                break;
            case OPT_BATCH2_RW:
                batch2.rw_mode = parse_rw_arg(optarg);
                break;
            case 't':
                duration_s = atoi(optarg);
                break;
            case 'm':
                buf_size_mb = (uint64_t)atoll(optarg);
                break;
            case 'h':
                usage(argv[0]);
                return 0;
            default:
                usage(argv[0]);
                return 1;
            }
        }
    }

    if (finalize_batch_config(&batch1) != 0 || finalize_batch_config(&batch2) != 0)
        return 1;

    if (duration_s <= 0) {
        fprintf(stderr, "Error: duration must be > 0\n");
        return 1;
    }
    if (buf_size_mb == 0) {
        fprintf(stderr, "Error: buffer size must be > 0\n");
        return 1;
    }
    if (numa_available() < 0) {
        fprintf(stderr, "Error: NUMA is not available on this system\n");
        return 1;
    }

    assign_default_cores(&batch1, &batch2);

    buf_size = buf_size_mb << 20;
    duration_ns = (uint64_t)duration_s * 1000000000ULL;
    batch_counts[0] = buf_size / batch1.stride;
    batch_counts[1] = buf_size / batch2.stride;

    if (batch_counts[0] == 0 || batch_counts[1] == 0) {
        fprintf(stderr, "Error: buffer size per thread is too small for the configured stride\n");
        return 1;
    }
    if (validate_effective_count(&batch1, batch_counts[0]) != 0 ||
        validate_effective_count(&batch2, batch_counts[1]) != 0)
        return 1;

    signal(SIGINT, sig_handler);
    signal(SIGTERM, sig_handler);

    total_threads = batch1.threads_num + batch2.threads_num;

    printf("=== Dual-Bandwidth Test Configuration ===\n");
    printf("  Duration           : %d s\n", duration_s);
    printf("  Buffer size/thread : %lu MB\n", buf_size_mb);
    printf("  Total threads      : %d\n", total_threads);
    for (int b = 0; b < 2; b++) {
        batch_config_t *cfg = batches[b];
        printf("  %s threads         : %d\n", cfg->name, cfg->threads_num);
        printf("  %s cores           : ", cfg->name);
        for (int i = 0; i < cfg->threads_num; i++)
            printf("%d%s", cfg->cores[i], (i < cfg->threads_num - 1) ? "," : "");
        if (cfg->threads_num == 0)
            printf("(none)");
        printf("\n");
        printf("  %s NUMA node       : %d\n", cfg->name, cfg->node);
        printf("  %s stride          : %lu bytes\n", cfg->name, cfg->stride);
        printf("  %s channel         : %d (%s)\n",
               cfg->name,
               cfg->mem_channel,
               cfg->stride >= 128 ? "active" : "ignored, stride < 128");
        printf("  %s pattern         : %s\n",
               cfg->name,
               cfg->pattern == ACCESS_SEQUENTIAL ? "sequential" : "random");
        printf("  %s R/W mode        : %s\n", cfg->name, rw_mode_to_str(cfg->rw_mode));
        printf("  %s msleep          : %d ms\n", cfg->name, cfg->sleep_ms);
        printf("  %s chain len       : %lu\n", cfg->name, batch_counts[b]);
    }
    printf("=========================================\n\n");

    if (total_threads > 0) {
        all_bufs = calloc((size_t)total_threads, sizeof(void *));
        all_chases = calloc((size_t)total_threads, sizeof(uint64_t *));
        all_ctxs = calloc((size_t)total_threads, sizeof(bandwidth_ctx_t));
        all_tids = calloc((size_t)total_threads, sizeof(pthread_t));
        if (!all_bufs || !all_chases || !all_ctxs || !all_tids) {
            fprintf(stderr, "Error: failed to allocate thread structures\n");
            return 1;
        }
    }

    if (total_threads > 0 && pthread_barrier_init(&start_barrier, NULL, (unsigned int)total_threads) != 0) {
        fprintf(stderr, "Error: failed to initialize start barrier\n");
        return 1;
    }
    barrier_inited = (total_threads > 0);

    {
        int global_thread_idx = 0;
        for (int b = 0; b < 2; b++) {
            batch_config_t *cfg = batches[b];
            uint64_t *shared_chase = NULL;

            if (cfg->threads_num == 0)
                continue;

            shared_chase = (uint64_t *)malloc(sizeof(uint64_t) * batch_counts[b]);
            if (!shared_chase) {
                fprintf(stderr, "Error: failed to allocate %s chase index\n", cfg->name);
                return 1;
            }
            if (build_chasing_index(shared_chase, batch_counts[b], cfg->pattern) != 0) {
                fprintf(stderr, "Error: failed to build %s chase index\n", cfg->name);
                free(shared_chase);
                return 1;
            }

            for (int i = 0; i < cfg->threads_num; i++, global_thread_idx++) {
                void *buf = alloc_on_node(buf_size, cfg->node);
                void *(*thread_entry)(void *);
                int thread_rw_mode;

                if (!buf) {
                    fprintf(stderr, "Error: failed to allocate %s buffer %d on node %d\n",
                            cfg->name, i, cfg->node);
                    free(shared_chase);
                    return 1;
                }

                thread_entry = select_thread_entry(cfg->rw_mode, i);
                thread_rw_mode = select_thread_rw_mode(cfg->rw_mode, i);

                all_bufs[global_thread_idx] = buf;
                all_chases[global_thread_idx] = shared_chase;
                all_ctxs[global_thread_idx].batch_name = cfg->name;
                all_ctxs[global_thread_idx].batch_id = cfg->batch_id;
                all_ctxs[global_thread_idx].thread_idx = i;
                all_ctxs[global_thread_idx].buf = buf;
                all_ctxs[global_thread_idx].chase_idx = shared_chase;
                all_ctxs[global_thread_idx].access_pattern = cfg->pattern;
                all_ctxs[global_thread_idx].count = batch_counts[b];
                all_ctxs[global_thread_idx].stride = cfg->stride;
                all_ctxs[global_thread_idx].mem_channel = cfg->mem_channel;
                all_ctxs[global_thread_idx].core_id = cfg->cores[i];
                all_ctxs[global_thread_idx].duration_ns = duration_ns;
                all_ctxs[global_thread_idx].sleep_ms = cfg->sleep_ms;
                all_ctxs[global_thread_idx].rw_mode = thread_rw_mode;
                all_ctxs[global_thread_idx].start_barrier = barrier_inited ? &start_barrier : NULL;
                all_ctxs[global_thread_idx].total_bytes = 0;

                if (pthread_create(&all_tids[global_thread_idx], NULL, thread_entry, &all_ctxs[global_thread_idx]) != 0) {
                    fprintf(stderr, "Error: failed to create %s thread %d\n", cfg->name, i);
                    free(shared_chase);
                    return 1;
                }
                created_threads++;
            }
        }
    }

    for (int i = 0; i < created_threads; i++) {
        int error = pthread_join(all_tids[i], NULL);
        if (error) {
            fprintf(stderr, "Error: pthread_join: %s\n", strerror(error));
            return 1;
        }
    }
    if (g_stop) {
        fprintf(stderr, "Interrupted: measurement discarded\n");
        return 130;
    }
    for (int i = 0; i < created_threads; i++) {
        int node = batches[all_ctxs[i].batch_id - 1]->node;
        if (verify_on_node(all_bufs[i], buf_size, node, "after") != 0)
            return 1;
    }

    {
        uint64_t batch_totals[2] = {0, 0};
        uint64_t total_bw_bytes = 0;

        printf("\n=== Results ===\n");
        for (int i = 0; i < created_threads; i++) {
            double bw_mb = (double)all_ctxs[i].total_bytes / (1024.0 * 1024.0);
            double bw_mbps = bw_mb / (double)duration_s;
            int batch_slot = all_ctxs[i].batch_id - 1;

            printf("  %s thread %2d (core %3d, mode %-11s): %.2f MB/s  (%.2f MB total)\n",
                   all_ctxs[i].batch_name,
                   all_ctxs[i].thread_idx,
                   all_ctxs[i].core_id,
                   rw_mode_to_str(all_ctxs[i].rw_mode),
                   bw_mbps,
                   bw_mb);

            batch_totals[batch_slot] += all_ctxs[i].total_bytes;
            total_bw_bytes += all_ctxs[i].total_bytes;
        }

        for (int b = 0; b < 2; b++) {
            double batch_mb = (double)batch_totals[b] / (1024.0 * 1024.0);
            double batch_mbps = batch_mb / (double)duration_s;
            printf("  %s total          : %.2f MB/s  (%.2f MB total)\n",
                   batches[b]->name,
                   batch_mbps,
                   batch_mb);
        }

        printf("  overall total     : %.2f MB/s  (%.2f MB total)\n",
               (double)total_bw_bytes / (1024.0 * 1024.0) / (double)duration_s,
               (double)total_bw_bytes / (1024.0 * 1024.0));
        printf("=================\n");

        printf("\nSUMMARY: batch1_threads=%d, batch1_channel=%d, batch1_bw=%.2f MB/s, "
               "batch2_threads=%d, batch2_channel=%d, batch2_bw=%.2f MB/s, total_bw=%.2f MB/s\n",
               batch1.threads_num,
               batch1.mem_channel,
               (double)batch_totals[0] / (1024.0 * 1024.0) / (double)duration_s,
               batch2.threads_num,
               batch2.mem_channel,
               (double)batch_totals[1] / (1024.0 * 1024.0) / (double)duration_s,
               (double)total_bw_bytes / (1024.0 * 1024.0) / (double)duration_s);
    }

    if (created_threads > 0) {
        uint64_t *last_shared_chase = NULL;
        for (int i = 0; i < created_threads; i++) {
            if (all_chases[i] && all_chases[i] != last_shared_chase) {
                free(all_chases[i]);
                last_shared_chase = all_chases[i];
            }
            if (all_bufs[i])
                numa_free(all_bufs[i], buf_size);
        }
    }

    free(all_bufs);
    free(all_chases);
    free(all_ctxs);
    free(all_tids);

    if (barrier_inited)
        pthread_barrier_destroy(&start_barrier);

    return 0;
}
