#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <numa.h>
#include <numaif.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define MIB (1ULL << 20)
#define HUGE (2 * MIB)
#define PAGE 4096ULL
#define WORKERS 30
#define BUFFERS (WORKERS + 1)
#define BW_MIB 128
#define PROBE_MIB 256
#define BATCH 256

typedef struct { unsigned char *base; size_t size; uint64_t *frames; } buffer_t;
typedef struct { int cpu, value, probe, bit; buffer_t *buffer; uint64_t accesses, elapsed, begin; double rate; } worker_t;
typedef struct { const char *name; int group0, group1, probe_value; } phase_t;
static const phase_t phases[] = {
    {"idle", 0, 0, 0},
    {"same_4", 4, 0, 0}, {"opposite_4", 0, 4, 0},
    {"same_8", 8, 0, 0}, {"opposite_8", 0, 8, 0},
    {"same_15", 15, 0, 0}, {"opposite_15", 0, 15, 0},
    {"same_30_zero", 30, 0, 0}, {"split_30_zero", 15, 15, 0},
    {"same_30_one", 0, 30, 1}, {"split_30_one", 15, 15, 1}
};
#define PHASES (sizeof(phases) / sizeof(phases[0]))
static buffer_t buffers[BUFFERS];
static int pagemap_fd, node_id, first_cpu;
static uint64_t region_start, region_end, rng = 0xc81ec0deULL;
static pthread_barrier_t barrier;
static uint64_t measure_start, measure_end;
static volatile sig_atomic_t stopped;

static void fail(const char *s) { perror(s); exit(1); }
static void stop(int n) { (void)n; stopped = 1; }
static uint64_t now(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &ts)) fail("clock_gettime");
    return (uint64_t)ts.tv_sec * 1000000000ULL + ts.tv_nsec;
}
static uint64_t random64(void) {
    rng ^= rng >> 12; rng ^= rng << 25; rng ^= rng >> 27;
    return rng * 0x2545f4914f6cdd1dULL;
}
static void pin(int cpu) {
    cpu_set_t mask; CPU_ZERO(&mask); CPU_SET(cpu, &mask);
    if (sched_setaffinity(0, sizeof(mask), &mask)) fail("CPU affinity");
}
static uint64_t integer(const char *s) {
    char *end; errno = 0; uint64_t x = strtoull(s, &end, 0);
    if (*s == '-' || !*s || *end || errno) { fprintf(stderr, "Invalid number: %s\n", s); exit(2); }
    return x;
}
static size_t offset(size_t line, int bit, int value) {
    size_t low = (1ULL << (bit - 6)) - 1;
    return (((line & ~low) << 1) | (line & low) | ((size_t)value << (bit - 6))) * 64;
}
static uint64_t read_frame(unsigned char *va) {
    uint64_t entries[512];
    if (pread(pagemap_fd, entries, sizeof(entries), (off_t)((uintptr_t)va / PAGE * 8)) != sizeof(entries))
        fail("pagemap read");
    uint64_t first = entries[0] & ((1ULL << 55) - 1);
    if (!first || first % 512) { fprintf(stderr, "Visible, aligned huge-page PFNs required\n"); exit(1); }
    for (int i = 0; i < 512; i++)
        if (!(entries[i] & (1ULL << 63)) || (entries[i] & ((1ULL << 55) - 1)) != first + (uint64_t)i) {
            fprintf(stderr, "Contiguous 2 MiB pages required; allocation or placement changed\n"); exit(1);
        }
    uint64_t pa = first * PAGE;
    if (pa < region_start || pa + HUGE > region_end) {
        fprintf(stderr, "Allocation outside target CXL region\n"); exit(1);
    }
    return pa;
}
static void allocate_buffer(int id, FILE *audit) {
    buffer_t *b = &buffers[id];
    b->size = 2 * MIB * (id == WORKERS ? PROBE_MIB : BW_MIB);
    unsigned char *mapping = mmap(NULL, b->size + HUGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mapping == MAP_FAILED) fail("mmap");
    uintptr_t aligned = ((uintptr_t)mapping + HUGE - 1) & ~(HUGE - 1);
    size_t prefix = aligned - (uintptr_t)mapping;
    if (prefix && munmap(mapping, prefix)) fail("munmap prefix");
    if (munmap((void *)(aligned + b->size), HUGE - prefix)) fail("munmap suffix");
    b->base = (void *)aligned;
    struct bitmask *mask = numa_allocate_nodemask();
    if (!mask) fail("NUMA mask");
    numa_bitmask_setbit(mask, node_id);
    if (mbind(b->base, b->size, MPOL_BIND, mask->maskp, mask->size, 0)) fail("mbind");
    numa_free_nodemask(mask);
    if (madvise(b->base, b->size, MADV_HUGEPAGE)) fail("MADV_HUGEPAGE");
    b->frames = calloc(b->size / HUGE, sizeof(uint64_t));
    if (!b->frames) fail("frame metadata");
    for (size_t j = 0; j < b->size / HUGE; j++) {
        if (stopped) exit(130);
        *(volatile uint64_t *)(b->base + j * HUGE) = j + 1;
        b->frames[j] = read_frame(b->base + j * HUGE);
        fprintf(audit, "%d,%zu,0x%" PRIx64 ",%llu\n", id, j, b->frames[j], HUGE);
    }
    if (mlock(b->base, b->size)) fail("mlock owned buffer");
}
static size_t verify_buffers(void) {
    size_t checked = 0;
    for (int i = 0; i < BUFFERS; i++) {
        buffer_t *b = &buffers[i];
        for (size_t j = 0; j < b->size / HUGE; j++) {
            void *page = b->base + j * HUGE; int status;
            if (read_frame(page) != b->frames[j]) { fprintf(stderr, "Physical page changed\n"); exit(1); }
            if (numa_move_pages(0, 1, &page, NULL, &status, 0)) fail("NUMA placement query");
            if (status != node_id) { fprintf(stderr, "NUMA placement changed\n"); exit(1); }
            checked += 512;
        }
    }
    return checked;
}
static void prepare_probe(int bit) {
    buffer_t *b = &buffers[WORKERS];
    size_t count = b->size / 2 / 64;
    uint32_t *order = malloc(count * sizeof(*order));
    if (!order) fail("probe order");
    for (size_t j = 0; j < count; j++) order[j] = j;
    for (size_t j = count - 1; j; j--) {
        size_t k = random64() % (j + 1);
        uint32_t tmp = order[j]; order[j] = order[k]; order[k] = tmp;
    }
    /* The same permutation is used for both values; corresponding addresses
       differ in exactly the tested physical bit within verified huge pages. */
    for (int value = 0; value < 2; value++)
        for (size_t j = 0; j < count; j++)
            *(uintptr_t *)(b->base + offset(order[j], bit, value)) =
                (uintptr_t)(b->base + offset(order[(j + 1) % count], bit, value));
    free(order);
}
static void flush_probe(int bit, int value) {
    buffer_t *b = &buffers[WORKERS];
    for (size_t j = 0; j < b->size / 2 / 64; j++)
        __asm__ volatile("clflush (%0)" :: "r"(b->base + offset(j, bit, value)) : "memory");
    __asm__ volatile("mfence" ::: "memory");
}
static inline void read_line(const void *p) {
    __asm__ volatile("movq (%0), %%rax" :: "r"(p) : "rax", "memory");
}
static inline uintptr_t chase(uintptr_t p) {
    __asm__ volatile("movq (%1), %0" : "=r"(p) : "r"(p) : "memory");
    return p;
}
static void batch(worker_t *w, size_t *pos, uintptr_t *pointer) {
    if (w->probe) {
        for (int j = 0; j < BATCH / 8; j++) {
            *pointer = chase(*pointer); *pointer = chase(*pointer);
            *pointer = chase(*pointer); *pointer = chase(*pointer);
            *pointer = chase(*pointer); *pointer = chase(*pointer);
            *pointer = chase(*pointer); *pointer = chase(*pointer);
        }
    } else {
        unsigned char *base = w->buffer->base;
        for (int j = 0; j < BATCH; j += 8) {
            read_line(base + offset(*pos + j + 0, w->bit, w->value));
            read_line(base + offset(*pos + j + 1, w->bit, w->value));
            read_line(base + offset(*pos + j + 2, w->bit, w->value));
            read_line(base + offset(*pos + j + 3, w->bit, w->value));
            read_line(base + offset(*pos + j + 4, w->bit, w->value));
            read_line(base + offset(*pos + j + 5, w->bit, w->value));
            read_line(base + offset(*pos + j + 6, w->bit, w->value));
            read_line(base + offset(*pos + j + 7, w->bit, w->value));
        }
        *pos = (*pos + BATCH) % (w->buffer->size / 2 / 64);
    }
}
static void *worker(void *argument) {
    worker_t *w = argument;
    pin(w->cpu);
    size_t pos = 0;
    uintptr_t pointer = (uintptr_t)(w->buffer->base + offset(0, w->bit, w->value));
    int status = pthread_barrier_wait(&barrier);
    if (status && status != PTHREAD_BARRIER_SERIAL_THREAD) { errno = status; fail("barrier"); }
    uint64_t time = now();
    while (time < measure_start && !stopped) { batch(w, &pos, &pointer); time = now(); }
    w->begin = time;
    while (time < measure_end && !stopped) { batch(w, &pos, &pointer); w->accesses += BATCH; time = now(); }
    w->elapsed = time - w->begin;
    if (!w->elapsed || !w->accesses) { fprintf(stderr, "Empty timing interval\n"); exit(1); }
    w->rate = w->probe ? (double)w->elapsed / w->accesses : (double)w->accesses * 64 / w->elapsed;
    return NULL;
}
static void run_phase(int bit, int trial, int phase, int ordinal, double seconds, FILE *raw, FILE *checks) {
    const phase_t *p = &phases[phase];
    size_t checked = verify_buffers();
    fprintf(checks, "%d,%d,%s,%d,before,%zu,1\n", bit, trial, p->name, ordinal, checked);
    fflush(checks);
    flush_probe(bit, p->probe_value);
    int count = p->group0 + p->group1;
    pthread_t threads[BUFFERS]; worker_t contexts[BUFFERS] = {0};
    int status = pthread_barrier_init(&barrier, NULL, count + 2);
    if (status) { errno = status; fail("barrier init"); }
    for (int i = 0; i <= count; i++) {
        worker_t *w = &contexts[i];
        w->cpu = first_cpu + i;
        w->probe = i == 0; w->bit = bit;
        w->buffer = &buffers[i == 0 ? WORKERS : i - 1];
        w->value = i == 0 ? p->probe_value : i <= p->group0 ? 0 : 1;
        status = pthread_create(&threads[i], NULL, worker, w);
        if (status) { errno = status; fail("pthread_create"); }
    }
    measure_start = now() + 500000000ULL;
    measure_end = measure_start + (uint64_t)(seconds * 1e9);
    status = pthread_barrier_wait(&barrier);
    if (status && status != PTHREAD_BARRIER_SERIAL_THREAD) { errno = status; fail("barrier"); }
    for (int i = 0; i <= count; i++) {
        status = pthread_join(threads[i], NULL);
        if (status) { errno = status; fail("pthread_join"); }
    }
    pthread_barrier_destroy(&barrier);
    if (stopped) return;
    double bw[2] = {0, 0};
    uint64_t earliest = UINT64_MAX, latest = 0, shortest = UINT64_MAX, longest = 0;
    for (int i = 0; i <= count; i++) {
        worker_t *w = &contexts[i];
        if (i) bw[w->value] += w->rate;
        if (w->begin < earliest) earliest = w->begin;
        if (w->begin > latest) latest = w->begin;
        if (w->elapsed < shortest) shortest = w->elapsed;
        if (w->elapsed > longest) longest = w->elapsed;
    }
    if (shortest < seconds * .95e9 || latest - earliest > 10000000) {
        fprintf(stderr, "Worker scheduling prevented a synchronized measurement\n"); exit(1);
    }
    checked = verify_buffers();
    fprintf(checks, "%d,%d,%s,%d,after,%zu,1\n", bit, trial, p->name, ordinal, checked);
    fflush(checks);
    fprintf(raw, "%d,%d,%s,%d,%d,%d,%d,%.3f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f,1,1\n",
            bit, trial, p->name, ordinal, p->group0, p->group1, p->probe_value, seconds,
            bw[0], bw[1], bw[0] + bw[1], contexts[0].rate,
            shortest / 1e9, longest / 1e9, (latest - earliest) / 1e6);
    fflush(raw);
    printf("PA%d trial %d %s: %.3f GB/s; probe %.1f ns\n", bit, trial, p->name, bw[0] + bw[1], contexts[0].rate);
}
int main(int argc, char **argv) {
    const char *out = NULL, *bits_arg = "6,7,17";
    int trials = 3; double seconds = 3; node_id = first_cpu = -1;
    for (int i = 1; i < argc; i += 2) {
        if (i + 1 == argc) return 2;
        if (!strcmp(argv[i], "--out")) out = argv[i + 1];
        else if (!strcmp(argv[i], "--bits")) bits_arg = argv[i + 1];
        else if (!strcmp(argv[i], "--seconds")) seconds = integer(argv[i + 1]);
        else if (!strcmp(argv[i], "--region-start")) region_start = integer(argv[i + 1]);
        else if (!strcmp(argv[i], "--region-end")) region_end = integer(argv[i + 1]);
        else {
            uint64_t value = integer(argv[i + 1]);
            if (value > INT_MAX) return 2;
            if (!strcmp(argv[i], "--node")) node_id = value;
            else if (!strcmp(argv[i], "--cpu")) first_cpu = value;
            else if (!strcmp(argv[i], "--trials")) trials = value;
            else { fprintf(stderr, "Unknown option: %s\n", argv[i]); return 2; }
        }
    }
    if (!out || node_id < 0 || first_cpu < 0 || first_cpu + WORKERS >= CPU_SETSIZE ||
        trials < 1 || trials > 20 || seconds < 1 || seconds > 30 || region_start >= region_end) return 2;
    int bits[15], nbits = 0; char *arg = strdup(bits_arg);
    if (!arg) fail("bits allocation");
    for (char *s = strtok(arg, ","); s; s = strtok(NULL, ",")) {
        uint64_t parsed_bit = integer(s);
        if (parsed_bit < 6 || parsed_bit > 20 || nbits == 15) return 2;
        int bit = parsed_bit;
        for (int i = 0; i < nbits; i++) if (bits[i] == bit) return 2;
        bits[nbits++] = bit;
    }
    free(arg); if (!nbits) return 2;
    setvbuf(stdout, NULL, _IOLBF, 0);
    signal(SIGINT, stop); signal(SIGTERM, stop);
    pin(first_cpu);
    pagemap_fd = open("/proc/self/pagemap", O_RDONLY);
    if (pagemap_fd < 0) fail("pagemap");
    char path[PATH_MAX];
    if (snprintf(path, sizeof(path), "%s/allocation.csv", out) >= (int)sizeof(path)) return 2;
    FILE *audit = fopen(path, "wx"); if (!audit) fail("allocation.csv");
    fprintf(audit, "buffer,block,physical_base,bytes\n");
    for (int i = 0; i < BUFFERS; i++) allocate_buffer(i, audit);
    fclose(audit);
    printf("Allocated and locked 8192 MiB of owned CXL memory\n");
    snprintf(path, sizeof(path), "%s/placement-checks.csv", out);
    FILE *checks = fopen(path, "wx"); if (!checks) fail("placement-checks.csv");
    fprintf(checks, "bit,trial,phase,ordinal,when,pages_checked,valid\n");
    snprintf(path, sizeof(path), "%s/measurements.csv", out);
    FILE *raw = fopen(path, "wx"); if (!raw) fail("measurements.csv");
    fprintf(raw, "bit,trial,phase,ordinal,threads_zero,threads_one,probe_value,duration_s,bw_zero_gbs,bw_one_gbs,bw_total_gbs,probe_ns,elapsed_min_s,elapsed_max_s,start_skew_ms,pfn_stable,node_verified\n");
    for (int b = 0; b < nbits && !stopped; b++) {
        prepare_probe(bits[b]);
        for (int trial = 1; trial <= trials && !stopped; trial++) {
            int order[PHASES];
            for (size_t i = 0; i < PHASES; i++) order[i] = i;
            for (int i = PHASES - 1; i; i--) { int j = random64() % (i + 1), t = order[i]; order[i] = order[j]; order[j] = t; }
            for (size_t i = 0; i < PHASES && !stopped; i++) run_phase(bits[b], trial, order[i], i, seconds, raw, checks);
        }
    }
    fclose(raw); fclose(checks);
    for (int i = 0; i < BUFFERS; i++) { munmap(buffers[i].base, buffers[i].size); free(buffers[i].frames); }
    close(pagemap_fd);
    return stopped ? 130 : 0;
}
