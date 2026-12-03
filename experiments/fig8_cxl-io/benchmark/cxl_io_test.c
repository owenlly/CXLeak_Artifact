#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <numa.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "cxl_io_helpers.h"
#include "cxl_io_test.h"

static volatile sig_atomic_t g_stop = 0;
static volatile uint64_t g_sink = 0;

static void sig_handler(int sig)
{
    (void)sig;
    g_stop = 1;
}


static void *bandwidth_thread_fn(void *arg)
{
    bandwidth_ctx_t *ctx = (bandwidth_ctx_t *)arg;
    uint64_t bw_ch_offset;
    uint8_t *base;
    uint64_t *chase;
    uint64_t count;
    uint64_t stream_pos = 0;
    uint64_t random_pos = 0;

    if (pin_to_core(ctx->core_id) != 0) {
        fprintf(stderr, "[bw-%d] ERROR: failed to pin to core %d: %s\n",
                ctx->core_id, ctx->core_id, strerror(errno));
        exit(EXIT_FAILURE);
    }

    bw_ch_offset = (ctx->stride >= 128 && ctx->mem_channel == 1) ? 64ULL : 0ULL;
    base = (uint8_t *)((uint64_t)ctx->buf + bw_ch_offset);
    chase = ctx->chase_idx;
    count = (bw_ch_offset == 64ULL) ? (ctx->count - 1) : ctx->count;

    if (ctx->start_barrier != NULL) {
        int barrier_ret = pthread_barrier_wait(ctx->start_barrier);

        if (barrier_ret != 0 && barrier_ret != PTHREAD_BARRIER_SERIAL_THREAD) {
            fprintf(stderr, "[bw-%d] ERROR: pthread_barrier_wait failed: %d\n",
                    ctx->core_id, barrier_ret);
            exit(EXIT_FAILURE);
        }
    }

    {
        uint64_t start_ns = gettime_ns();
        uint64_t deadline_ns = start_ns + ctx->duration_ns;

        while (!*(ctx->stop_flag)) {
            uint64_t i;
            uint64_t bytes_this_round = 0;

            if (gettime_ns() >= deadline_ns) {
                break;
            }

            for (i = 0; i < count && !*(ctx->stop_flag); i++) {
                uint64_t idx;
                uint8_t *addr;

                if ((i & 0xff) == 0 && gettime_ns() >= deadline_ns) {
                    break;
                }

                if (ctx->access_pattern == ACCESS_RANDOM) {
                    idx = random_pos;
                    random_pos = chase[random_pos];
                } else {
                    idx = stream_pos++;
                    if (stream_pos == count) {
                        stream_pos = 0;
                    }
                }

                addr = base + idx * ctx->stride;
                if (ctx->rw_mode == RW_READ) {
                    BW_LOAD(addr);
                } else if (ctx->rw_mode == RW_WRITE) {
                    BW_STORE(addr);
                } else if (ctx->rw_mode == RW_NTWRITE) {
                    BW_NT_STORE(addr);
                } else if (ctx->rw_mode == RW_CLFLUSH) {
                    clflush(addr);
                } else if (ctx->rw_mode == RW_CLWB) {
                    clwb(addr);
                } else if (ctx->rw_mode == RW_READWRITE) {
                    if (i & 1) {
                        BW_STORE(addr);
                    } else {
                        BW_LOAD(addr);
                    }
                } else {
                    if (i & 1) {
                        BW_NT_STORE(addr);
                    } else {
                        BW_LOAD(addr);
                    }
                }

                bytes_this_round += DEFAULT_BLOCK_SIZE;
            }

            ctx->total_bytes += bytes_this_round;
            if (ctx->rw_mode == RW_NTWRITE ||
                ctx->rw_mode == RW_CLFLUSH ||
                ctx->rw_mode == RW_CLWB ||
                ctx->rw_mode == RW_READNTWRITE) {
                sfence();
            }
            msleep((unsigned int)ctx->sleep_ms);
        }
    }

    return NULL;
}

static int update_latency_result(latency_result_t *result,
                                 uint64_t cycles)
{
    if (result->accesses == 0) {
        result->min_cycles = cycles;
        result->max_cycles = cycles;
    } else {
        if (cycles < result->min_cycles) {
            result->min_cycles = cycles;
        }
        if (cycles > result->max_cycles) {
            result->max_cycles = cycles;
        }
    }

    result->avg_cycles += cycles;
    result->accesses++;

    return 0;
}

static void *cfg_latency_thread_fn(void *arg)
{
    latency_thread_ctx_t *ctx = (latency_thread_ctx_t *)arg;
    const options_t *opts = ctx->opts;
    uint8_t buf[8];
    char path[PATH_MAX];
    uint64_t start_ns;
    uint64_t duration_ns;
    int fd;

    memset(&ctx->result, 0, sizeof(ctx->result));

    if (pin_to_core(opts->lat_core) != 0) {
        fprintf(stderr, "[latency] ERROR: failed to pin to core %d: %s\n",
                opts->lat_core, strerror(errno));
        exit(EXIT_FAILURE);
    }
    if (build_config_path(path, sizeof(path), opts->bdf) != 0) {
        fprintf(stderr, "config path too long\n");
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        exit(EXIT_FAILURE);
    }
    fd = open_checked(path, O_RDONLY);
    if (fd < 0) {
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        exit(EXIT_FAILURE);
    }

    if (ctx->start_barrier != NULL) {
        int barrier_ret = pthread_barrier_wait(ctx->start_barrier);

        if (barrier_ret != 0 && barrier_ret != PTHREAD_BARRIER_SERIAL_THREAD) {
            fprintf(stderr, "[latency] ERROR: pthread_barrier_wait failed: %d\n", barrier_ret);
            ctx->result.error = 1;
            *(ctx->stop_flag) = 1;
            close(fd);
            exit(EXIT_FAILURE);
        }
    }

    start_ns = gettime_ns();
    duration_ns = (uint64_t)opts->lat_duration_s * 1000000000ULL;

    while (!*(ctx->stop_flag)) {
        uint64_t now_ns = gettime_ns();
        uint64_t begin;
        uint64_t end;
        uint64_t cycles;

        if (now_ns - start_ns >= duration_ns) {
            break;
        }

        begin = rdtscp_ordered();
        if (pread_exact(fd, buf, opts->cfg_width, opts->cfg_offset, "config read") != 0) {
            ctx->result.error = 1;
            break;
        }
        end = rdtscp_ordered();

        g_sink ^= load_le_value(buf, opts->cfg_width);
        cycles = end - begin;
        update_latency_result(&ctx->result, cycles);
    }

    close(fd);

    if (ctx->result.accesses > 0) {
        ctx->result.avg_cycles /= ctx->result.accesses;
    }

    return NULL;
}

static void *bar_latency_thread_fn(void *arg)
{
    latency_thread_ctx_t *ctx = (latency_thread_ctx_t *)arg;
    const options_t *opts = ctx->opts;
    char path[PATH_MAX];
    struct stat st;
    long page_size;
    off_t map_offset;
    off_t page_offset;
    size_t map_len;
    uint8_t *map = MAP_FAILED;
    uint64_t start_ns;
    uint64_t duration_ns;
    int fd;

    memset(&ctx->result, 0, sizeof(ctx->result));

    if (pin_to_core(opts->lat_core) != 0) {
        fprintf(stderr, "[latency] ERROR: failed to pin to core %d: %s\n",
                opts->lat_core, strerror(errno));
        exit(EXIT_FAILURE);
    }
    if (build_resource_path(path, sizeof(path), opts->bdf, opts->bar_index) != 0) {
        fprintf(stderr, "resource path too long\n");
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        exit(EXIT_FAILURE);
    }
    fd = open_checked(path, O_RDONLY | O_SYNC);
    if (fd < 0) {
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        exit(EXIT_FAILURE);
    }
    if (fstat(fd, &st) != 0) {
        fprintf(stderr, "fstat %s failed: %s\n", path, strerror(errno));
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        close(fd);
        exit(EXIT_FAILURE);
    }
    if ((off_t)(opts->bar_offset + (off_t)opts->bar_width) > st.st_size) {
        fprintf(stderr,
                "BAR latency read is out of range: offset=0x%jx width=%zu size=0x%jx\n",
                (uintmax_t)opts->bar_offset,
                opts->bar_width,
                (uintmax_t)st.st_size);
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        close(fd);
        exit(EXIT_FAILURE);
    }

    page_size = sysconf(_SC_PAGESIZE);
    if (page_size <= 0) {
        fprintf(stderr, "sysconf(_SC_PAGESIZE) failed\n");
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        close(fd);
        exit(EXIT_FAILURE);
    }

    map_offset = opts->bar_offset & ~((off_t)page_size - 1);
    page_offset = opts->bar_offset - map_offset;
    map_len = (size_t)page_offset + opts->bar_width;

    map = mmap(NULL, map_len, PROT_READ, MAP_SHARED, fd, map_offset);
    if (map == MAP_FAILED) {
        fprintf(stderr, "mmap %s failed: %s\n", path, strerror(errno));
        ctx->result.error = 1;
        *(ctx->stop_flag) = 1;
        close(fd);
        exit(EXIT_FAILURE);
    }

    if (ctx->start_barrier != NULL) {
        int barrier_ret = pthread_barrier_wait(ctx->start_barrier);

        if (barrier_ret != 0 && barrier_ret != PTHREAD_BARRIER_SERIAL_THREAD) {
            fprintf(stderr, "[latency] ERROR: pthread_barrier_wait failed: %d\n", barrier_ret);
            ctx->result.error = 1;
            *(ctx->stop_flag) = 1;
            munmap(map, map_len);
            close(fd);
            exit(EXIT_FAILURE);
        }
    }

    start_ns = gettime_ns();
    duration_ns = (uint64_t)opts->lat_duration_s * 1000000000ULL;

    while (!*(ctx->stop_flag)) {
        uint64_t now_ns = gettime_ns();
        uint64_t begin;
        uint64_t end;
        uint64_t cycles;
        uint64_t value;

        if (now_ns - start_ns >= duration_ns) {
            break;
        }

        begin = rdtscp_ordered();
        value = mmio_read_width((const volatile void *)(map + page_offset), opts->bar_width);
        end = rdtscp_ordered();
        if (value == UINT64_MAX) {
            fprintf(stderr, "unsupported MMIO width %zu\n", opts->bar_width);
            ctx->result.error = 1;
            break;
        }

        g_sink ^= value;
        cycles = end - begin;
        update_latency_result(&ctx->result, cycles);
    }

    munmap(map, map_len);
    close(fd);

    if (ctx->result.accesses > 0) {
        ctx->result.avg_cycles /= ctx->result.accesses;
    }

    return NULL;
}

static int run_test(const options_t *opts)
{
    void **bw_bufs = NULL;
    uint64_t **bw_chases = NULL;
    bandwidth_ctx_t *bw_ctxs = NULL;
    pthread_t *bw_tids = NULL;
    uint64_t *shared_chase = NULL;
    pthread_barrier_t start_barrier;
    latency_thread_ctx_t lat_ctx;
    pthread_t lat_tid;
    int barrier_inited = 0;
    size_t buf_size;
    uint64_t bw_count;
    int ret = 1;
    int i;

    memset(&lat_ctx, 0, sizeof(lat_ctx));
    g_stop = 0;

    if (numa_available() < 0) {
        fprintf(stderr, "NUMA is not available on this system\n");
        return 1;
    }

    print_configuration(opts);

    buf_size = (size_t)opts->buf_size_mb << 20;
    bw_count = buf_size / opts->bw_stride;
    if (bw_count == 0) {
        fprintf(stderr, "buffer size is too small for the selected stride\n");
        return 1;
    }

    if (opts->bw_threads_num > 0) {
        bw_bufs = calloc((size_t)opts->bw_threads_num, sizeof(void *));
        bw_chases = calloc((size_t)opts->bw_threads_num, sizeof(uint64_t *));
        bw_ctxs = calloc((size_t)opts->bw_threads_num, sizeof(bandwidth_ctx_t));
        bw_tids = calloc((size_t)opts->bw_threads_num, sizeof(pthread_t));
        if (bw_bufs == NULL || bw_chases == NULL || bw_ctxs == NULL || bw_tids == NULL) {
            fprintf(stderr, "failed to allocate bandwidth thread structures\n");
            goto out;
        }

        shared_chase = malloc(sizeof(uint64_t) * bw_count);
        if (shared_chase == NULL) {
            fprintf(stderr, "failed to allocate bandwidth chase index\n");
            goto out;
        }
        if (build_chasing_index(shared_chase, bw_count, opts->bw_pattern) != 0) {
            fprintf(stderr, "failed to build bandwidth chase index\n");
            goto out;
        }

        for (i = 0; i < opts->bw_threads_num; i++) {
            bw_bufs[i] = alloc_on_node(buf_size, opts->bw_node);
            if (bw_bufs[i] == NULL) {
                fprintf(stderr, "failed to allocate bandwidth buffer %d on node %d\n",
                        i, opts->bw_node);
                goto out;
            }
            bw_chases[i] = shared_chase;
        }
    }

    if (pthread_barrier_init(&start_barrier, NULL,
                             (unsigned int)(opts->bw_threads_num + 1)) != 0) {
        fprintf(stderr, "failed to initialize start barrier\n");
        goto out;
    }
    barrier_inited = 1;

    for (i = 0; i < opts->bw_threads_num; i++) {
        bw_ctxs[i].buf = bw_bufs[i];
        bw_ctxs[i].chase_idx = bw_chases[i];
        bw_ctxs[i].access_pattern = opts->bw_pattern;
        bw_ctxs[i].count = bw_count;
        bw_ctxs[i].stride = opts->bw_stride;
        bw_ctxs[i].mem_channel = opts->bw_mem_channel;
        bw_ctxs[i].core_id = opts->bw_cores[i];
        bw_ctxs[i].sleep_ms = opts->bw_sleep_ms;
        bw_ctxs[i].rw_mode = opts->bw_rw;
        bw_ctxs[i].start_barrier = &start_barrier;
        bw_ctxs[i].stop_flag = &g_stop;
        bw_ctxs[i].duration_ns = (uint64_t)opts->bw_duration_s * 1000000000ULL;
        bw_ctxs[i].total_bytes = 0;

        if (pthread_create(&bw_tids[i], NULL, bandwidth_thread_fn, &bw_ctxs[i]) != 0) {
            fprintf(stderr, "failed to create bandwidth thread %d\n", i);
            exit(EXIT_FAILURE);
        }
    }

    lat_ctx.opts = opts;
    lat_ctx.start_barrier = &start_barrier;
    lat_ctx.stop_flag = &g_stop;

    if (opts->lat_mode == LAT_MODE_CFG) {
        if (pthread_create(&lat_tid, NULL, cfg_latency_thread_fn, &lat_ctx) != 0) {
            fprintf(stderr, "failed to create cfg latency thread\n");
            exit(EXIT_FAILURE);
        }
    } else {
        if (pthread_create(&lat_tid, NULL, bar_latency_thread_fn, &lat_ctx) != 0) {
            fprintf(stderr, "failed to create bar latency thread\n");
            exit(EXIT_FAILURE);
        }
    }

    pthread_join(lat_tid, NULL);
    for (i = 0; i < opts->bw_threads_num; i++) {
        pthread_join(bw_tids[i], NULL);
        bw_tids[i] = 0;
    }

    if (lat_ctx.result.error || g_stop) {
        goto out;
    }

    printf("=== Results ===\n");
    printf("  Latency (avg)      : %" PRIu64 " cycles  (accesses: %" PRIu64 ")\n",
           lat_ctx.result.avg_cycles, lat_ctx.result.accesses);
    printf("  Latency (min)      : %" PRIu64 " cycles\n",
           lat_ctx.result.min_cycles);
    printf("  Latency (max)      : %" PRIu64 " cycles\n",
           lat_ctx.result.max_cycles);

    if (opts->bw_threads_num > 0) {
        uint64_t total_bw_bytes = 0;
        double total_bw_mbps;

        for (i = 0; i < opts->bw_threads_num; i++) {
            double bw_mb = (double)bw_ctxs[i].total_bytes / (1024.0 * 1024.0);
            double bw_mbps = opts->bw_duration_s > 0 ?
                             bw_mb / (double)opts->bw_duration_s : 0.0;

            printf("  BW thread %2d (core %3d, mode %-11s): %.2f MB/s  (%.2f MB total)\n",
                   i, opts->bw_cores[i], rw_mode_to_str(bw_ctxs[i].rw_mode), bw_mbps, bw_mb);
            total_bw_bytes += bw_ctxs[i].total_bytes;
        }

        total_bw_mbps = opts->bw_duration_s > 0 ?
                        (double)total_bw_bytes / (1024.0 * 1024.0) / (double)opts->bw_duration_s :
                        0.0;
        printf("  BW total           : %.2f MB/s\n", total_bw_mbps);
    } else {
        printf("  BW total           : 0.00 MB/s\n");
    }
    printf("================\n");

    ret = 0;

out:
    g_stop = 1;

    if (bw_tids != NULL) {
        for (i = 0; i < opts->bw_threads_num; i++) {
            if (bw_tids[i] != 0) {
                pthread_join(bw_tids[i], NULL);
            }
        }
    }
    if (barrier_inited) {
        pthread_barrier_destroy(&start_barrier);
    }
    if (bw_bufs != NULL) {
        for (i = 0; i < opts->bw_threads_num; i++) {
            if (bw_bufs[i] != NULL) {
                numa_free(bw_bufs[i], buf_size);
            }
        }
    }
    free(shared_chase);
    free(bw_bufs);
    free(bw_chases);
    free(bw_ctxs);
    free(bw_tids);
    return ret;
}

int main(int argc, char **argv)
{
    options_t opts;

    signal(SIGINT, sig_handler);
    signal(SIGTERM, sig_handler);

    if (parse_args(argc, argv, &opts) != 0) {
        usage(stderr, argv[0]);
        return 1;
    }

    return run_test(&opts);
}
