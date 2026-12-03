#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <numa.h>
#include <numaif.h>
#include <sched.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define HUGE (2ULL << 20)
#define GIB (1ULL << 30)
#define CHUNK (2ULL << 30)
#define PAGE 4096ULL
#define SEQUENCE 20
#define MIN_BASES 32

typedef struct { uint64_t pa; unsigned char *va; bool keep; } block_t;
typedef struct { void *va; size_t size; } chunk_t;
typedef struct {
    int position, sample;
    uint64_t pa[SEQUENCE + 1];
    unsigned char *va[SEQUENCE + 1];
} sample_t;
static volatile sig_atomic_t stopped;
static uint64_t rng = 0xc81ea2027ULL;
static int pagemap_fd, cpu_id, node_id, row_bit, col_bit;
static uint64_t row_mask;
static size_t block_count, lookup_count;
static block_t *blocks;
static uint32_t *lookup;

static void fail(const char *message) { perror(message); exit(1); }
static void on_signal(int signal_number) { (void)signal_number; stopped = 1; }
static uint64_t random64(void) {
    rng ^= rng >> 12; rng ^= rng << 25; rng ^= rng >> 27;
    return rng * 0x2545f4914f6cdd1dULL;
}
static uint64_t number(const char *s) {
    char *end; errno = 0;
    unsigned long long value = strtoull(s, &end, 0);
    if (*s == '-' || !*s || *end || errno) { fprintf(stderr, "Invalid number: %s\n", s); exit(2); }
    return value;
}
static uint64_t pagemap_entry(uint64_t va) {
    uint64_t entry;
    if (pread(pagemap_fd, &entry, sizeof(entry), (off_t)((va / PAGE) * 8)) != 8) fail("pagemap read");
    return entry;
}
static uint64_t physical(void *va) {
    uint64_t entry = pagemap_entry((uint64_t)va);
    if (!(entry & (1ULL << 63)) || !(entry & ((1ULL << 55) - 1))) {
        fprintf(stderr, "Page absent or PFN hidden; CAP_SYS_ADMIN is required\n"); exit(1);
    }
    return (entry & ((1ULL << 55) - 1)) * PAGE + ((uint64_t)va % PAGE);
}
static unsigned char *find_address(uint64_t pa) {
    uint64_t index = pa / HUGE;
    if (index >= lookup_count || !lookup[index]) return NULL;
    return blocks[lookup[index] - 1].va + pa % HUGE;
}
static bool index_block(unsigned char *va, uint64_t start, uint64_t end) {
    uint64_t entries[512];
    if (pread(pagemap_fd, entries, sizeof(entries), (off_t)(((uint64_t)va / PAGE) * 8)) != sizeof(entries))
        fail("pagemap block read");
    uint64_t first = entries[0] & ((1ULL << 55) - 1);
    bool valid = first && (first % 512 == 0);
    for (int i = 0; i < 512; i++)
        if (!(entries[i] & (1ULL << 63)) || (entries[i] & ((1ULL << 55) - 1)) != first + (uint64_t)i)
            valid = false;
    if (!valid) return false;
    uint64_t pa = first * PAGE;
    if (pa < start || pa + HUGE > end) { fprintf(stderr, "Allocation escaped requested CXL region\n"); exit(1); }
    if (lookup[pa / HUGE]) { fprintf(stderr, "Duplicate physical block\n"); exit(1); }
    blocks[block_count] = (block_t){.pa = pa, .va = va, .keep = false};
    lookup[pa / HUGE] = (uint32_t)++block_count;
    return true;
}
static void *allocate_chunk(size_t size, uint64_t start, uint64_t end) {
    unsigned char *mapping = mmap(NULL, size + HUGE, PROT_READ | PROT_WRITE,
                                 MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mapping == MAP_FAILED) fail("mmap");
    uintptr_t aligned = ((uintptr_t)mapping + HUGE - 1) & ~(HUGE - 1);
    size_t prefix = aligned - (uintptr_t)mapping;
    if (prefix && munmap(mapping, prefix)) fail("munmap prefix");
    if (munmap((void *)(aligned + size), HUGE - prefix)) fail("munmap suffix");
    void *base = (void *)aligned;
    struct bitmask *mask = numa_allocate_nodemask();
    if (!mask) fail("numa mask");
    numa_bitmask_setbit(mask, node_id);
    if (mbind(base, size, MPOL_BIND, mask->maskp, mask->size, 0)) fail("mbind");
    numa_free_nodemask(mask);
    if (madvise(base, size, MADV_HUGEPAGE)) fail("MADV_HUGEPAGE");
    for (size_t offset = 0; offset < size && !stopped; offset += HUGE) {
        unsigned char *va = (unsigned char *)base + offset;
        *(volatile uint64_t *)va = offset + 1;
        if (!index_block(va, start, end)) {
            /* THP may fall back. Fault all base pages, then accept only a verified contiguous block. */
            for (size_t j = PAGE; j < HUGE; j += PAGE) *(volatile uint64_t *)(va + j) = j + 1;
            if (!index_block(va, start, end) && madvise(va, HUGE, MADV_DONTNEED)) fail("discard fragmented block");
        }
    }
    return base;
}
static inline void serialize(void) {
    unsigned int a = 0, b, c, d;
    __asm__ volatile("cpuid" : "+a"(a), "=b"(b), "=c"(c), "=d"(d) :: "memory");
}
static inline uint64_t ticks(void) {
    unsigned int lo, hi;
    __asm__ volatile("rdtscp\n\tlfence" : "=a"(lo), "=d"(hi) :: "rcx", "memory");
    return ((uint64_t)hi << 32) | lo;
}
static inline void flush(void *p) { __asm__ volatile("clflush (%0)" :: "r"(p) : "memory"); }
static inline void fence(void) { __asm__ volatile("mfence" ::: "memory"); }
/* The conflict addresses change only the device's row field. The additional
 * hit address changes only a column bit of the first conflict address. */
static bool make_sample(uint64_t base, sample_t *sample)
{
    for (int i = 0; i < SEQUENCE; i++) {
        uint64_t pa = base + ((uint64_t)i << row_bit);
        if (((pa ^ base) & ~row_mask) || !find_address(pa)) return false;
        if (sample) {
            sample->pa[i] = pa;
            sample->va[i] = find_address(pa);
        }
    }
    uint64_t hit = base ^ (1ULL << col_bit);
    if (!find_address(hit)) return false;
    if (sample) {
        sample->pa[SEQUENCE] = hit;
        sample->va[SEQUENCE] = find_address(hit);
    }
    return true;
}

static void verify_sample(sample_t *sample, FILE *checks, const char *when)
{
    void *pages[SEQUENCE + 1]; int status[SEQUENCE + 1];
    if (sched_getcpu() != cpu_id) { fprintf(stderr, "CPU placement changed\n"); exit(1); }
    for (int i = 0; i <= SEQUENCE; i++) {
        if (physical(sample->va[i]) != sample->pa[i]) {
            fprintf(stderr, "Selected physical page moved\n"); exit(1);
        }
        pages[i] = (void *)((uintptr_t)sample->va[i] & ~(PAGE - 1));
    }
    if (numa_move_pages(0, SEQUENCE + 1, pages, NULL, status, 0)) fail("query NUMA placement");
    for (int i = 0; i <= SEQUENCE; i++) {
        if (status[i] != node_id) { fprintf(stderr, "Wrong NUMA node: %d\n", status[i]); exit(1); }
    }
    fprintf(checks, "%d,%d,%s,%d,1,1\n", sample->position, sample->sample, when, SEQUENCE + 1);
}

/* Preserve the original split loops, serialization and cache-flush sequence.
 * These are independent scalar loads, not a pointer chase. */
static __attribute__((noinline)) uint64_t measure_hit(sample_t *s, int repeats)
{
    int h = s->position;
    uint64_t sum = 0;
    for (int j = 0; j < SEQUENCE - 1; j++) (void)*(volatile uint64_t *)s->va[j];
    (void)*(volatile uint64_t *)s->va[SEQUENCE];
    for (int j = 0; j < SEQUENCE - 1; j++) flush(s->va[j]);
    flush(s->va[SEQUENCE]);
    for (int i = 0; i < repeats && !stopped; i++) {
        serialize(); fence();
        uint64_t begin = ticks();
        for (int j = 0; j < h; j++) (void)*(volatile uint64_t *)s->va[j];
        (void)*(volatile uint64_t *)s->va[SEQUENCE];
        for (int j = h; j < SEQUENCE - 1; j++) (void)*(volatile uint64_t *)s->va[j];
        fence();
        uint64_t finish = ticks();
        sum += finish - begin;
        for (int j = 0; j < SEQUENCE - 1; j++) flush(s->va[j]);
        flush(s->va[SEQUENCE]);
    }
    return sum;
}

static __attribute__((noinline)) uint64_t measure_conflict(sample_t *s, int repeats)
{
    int h = s->position;
    uint64_t sum = 0;
    for (int j = 0; j < SEQUENCE; j++) (void)*(volatile uint64_t *)s->va[j];
    for (int j = 0; j < SEQUENCE; j++) flush(s->va[j]);
    for (int i = 0; i < repeats && !stopped; i++) {
        serialize(); fence();
        uint64_t begin = ticks();
        for (int j = 0; j < h; j++) (void)*(volatile uint64_t *)s->va[j];
        (void)*(volatile uint64_t *)s->va[h];
        for (int j = h + 1; j < SEQUENCE; j++) (void)*(volatile uint64_t *)s->va[j];
        fence();
        uint64_t finish = ticks();
        sum += finish - begin;
        for (int j = 0; j < SEQUENCE; j++) flush(s->va[j]);
    }
    return sum;
}

static FILE *new_file(const char *directory, const char *name)
{
    char path[PATH_MAX];
    if (snprintf(path, sizeof(path), "%s/%s", directory, name) >= (int)sizeof(path)) {
        errno = ENAMETOOLONG; fail("output path");
    }
    FILE *handle = fopen(path, "wx");
    if (!handle) fail(path);
    return handle;
}

int main(int argc, char **argv)
{
    const char *out = NULL;
    uint64_t start = 0, end = 0;
    int max_gib = 240, pairs = 100, repeats = 2000;
    cpu_id = node_id = row_bit = col_bit = -1;
    for (int i = 1; i < argc; i += 2) {
        if (i + 1 == argc) { fprintf(stderr, "Missing option value\n"); return 2; }
        if (!strcmp(argv[i], "--out")) out = argv[i + 1];
        else {
            uint64_t value = number(argv[i + 1]);
            if (!strcmp(argv[i], "--region-start")) start = value;
            else if (!strcmp(argv[i], "--region-end")) end = value;
            else {
                if (value > INT_MAX) return 2;
                if (!strcmp(argv[i], "--node")) node_id = value;
                else if (!strcmp(argv[i], "--cpu")) cpu_id = value;
                else if (!strcmp(argv[i], "--max-gib")) max_gib = value;
                else if (!strcmp(argv[i], "--pairs")) pairs = value;
                else if (!strcmp(argv[i], "--repeats")) repeats = value;
                else if (!strcmp(argv[i], "--row-bit")) row_bit = value;
                else if (!strcmp(argv[i], "--column-bit")) col_bit = value;
                else { fprintf(stderr, "Unknown option: %s\n", argv[i]); return 2; }
            }
        }
    }
    if (!out || cpu_id < 0 || cpu_id >= CPU_SETSIZE || node_id < 0 ||
        numa_available() < 0 || node_id > numa_max_node() || sysconf(_SC_PAGESIZE) != PAGE ||
        max_gib < 2 || max_gib > 240 || max_gib % 2 || pairs < 10 || pairs > 1000 ||
        repeats < 100 || repeats > 100000 ||
        !((row_bit == 18 && col_bit == 8) || (row_bit == 22 && col_bit == 10)) ||
        start >= end || end > (1ULL << 44) || start % HUGE || end % HUGE) {
        fprintf(stderr, "Invalid configuration\n"); return 2;
    }
    row_mask = ((1ULL << (row_bit == 18 ? 18 : 16)) - 1) << row_bit;
    setvbuf(stdout, NULL, _IOLBF, 0);
    signal(SIGINT, on_signal); signal(SIGTERM, on_signal);
    cpu_set_t set; CPU_ZERO(&set); CPU_SET(cpu_id, &set);
    if (sched_setaffinity(0, sizeof(set), &set)) fail("CPU affinity");
    pagemap_fd = open("/proc/self/pagemap", O_RDONLY);
    if (pagemap_fd < 0) fail("open pagemap");
    blocks = calloc(((size_t)max_gib * GIB) / HUGE, sizeof(*blocks));
    lookup_count = end / HUGE;
    lookup = calloc(lookup_count, sizeof(*lookup));
    chunk_t *chunks = calloc(max_gib / 2, sizeof(*chunks));
    uint32_t *candidates = malloc(((size_t)max_gib * GIB / HUGE) * sizeof(*candidates));
    if (!blocks || !lookup || !chunks || !candidates) fail("metadata allocation");
    size_t candidate_count = 0;
    int chunk_count = 0;
    FILE *coverage = new_file(out, "coverage.csv");
    fprintf(coverage, "allocated_gib,indexed_2m_blocks,complete_sequence_bases\n");
    while (chunk_count < max_gib / 2 && !stopped) {
        void *base = allocate_chunk(CHUNK, start, end);
        chunks[chunk_count++] = (chunk_t){base, CHUNK};
        candidate_count = 0;
        for (size_t i = 0; i < block_count; i++)
            if (make_sample(blocks[i].pa, NULL)) candidates[candidate_count++] = i;
        printf("Allocated %d GiB; %zu contiguous 2 MiB blocks; %zu complete sequence bases\n",
               chunk_count * 2, block_count, candidate_count);
        fprintf(coverage, "%d,%zu,%zu\n", chunk_count * 2, block_count, candidate_count);
        fflush(coverage);
        if (candidate_count >= MIN_BASES) break;
    }
    fclose(coverage);
    if (stopped) return 130;
    if (candidate_count < MIN_BASES) { fprintf(stderr, "Insufficient owned physical-address coverage\n"); return 1; }
    size_t sample_count = (size_t)pairs * (SEQUENCE - 1);
    sample_t *samples = calloc(sample_count, sizeof(*samples));
    if (!samples) fail("sample allocation");
    for (size_t i = 0; i < sample_count && !stopped; i++) {
        sample_t *s = &samples[i];
        s->position = (int)(i / pairs) + 1;
        s->sample = (int)(i % pairs);
        bool found = false;
        for (int attempt = 0; attempt < 100000 && !stopped; attempt++) {
            block_t *b = &blocks[candidates[random64() % candidate_count]];
            uint64_t base = b->pa + (random64() % (HUGE / 64)) * 64;
            if (!make_sample(base, s)) continue;
            bool duplicate = false;
            for (int j = 0; j < s->sample; j++)
                if (samples[i - s->sample + j].pa[0] == base) duplicate = true;
            if (!duplicate) { found = true; break; }
        }
        if (!found) { fprintf(stderr, "Could not select complete unique address sets\n"); return 1; }
        for (int j = 0; j <= SEQUENCE; j++) blocks[lookup[s->pa[j] / HUGE] - 1].keep = true;
    }
    if (stopped) return 130;
    FILE *allocation = new_file(out, "allocation.csv");
    fprintf(allocation, "physical_base,bytes\n");
    size_t kept = 0;
    for (size_t i = 0; i < block_count; i++) {
        if (blocks[i].keep) {
            if (mlock(blocks[i].va, HUGE)) fail("mlock selected block");
            fprintf(allocation, "0x%" PRIx64 ",%llu\n", blocks[i].pa, HUGE);
            kept++;
        } else {
            if (madvise(blocks[i].va, HUGE, MADV_DONTNEED)) fail("release unused block");
            lookup[blocks[i].pa / HUGE] = 0;
        }
    }
    fclose(allocation);
    FILE *info = new_file(out, "allocation.json");
    fprintf(info, "{\"allocated_gib\":%d,\"retained_mib\":%zu,\"candidate_bases\":%zu,\"samples\":%zu}\n",
            chunk_count * 2, kept * 2, candidate_count, sample_count);
    fclose(info);
    FILE *raw = new_file(out, "samples.csv");
    FILE *addresses = new_file(out, "addresses.csv");
    FILE *checks = new_file(out, "placement-checks.csv");
    FILE *summary = new_file(out, "results.csv");
    fprintf(raw, "rh_addr_location,sample,repeats,mixed_sum_cycles,conflict_sum_cycles,mixed_cycles_per_access,conflict_cycles_per_access,mixed_legacy_cycles,conflict_legacy_cycles\n");
    fprintf(addresses, "rh_addr_location,sample,address_index,physical_address\n");
    fprintf(checks, "rh_addr_location,sample,when,addresses_checked,pfn_stable,node_verified\n");
    fprintf(summary, "rh_addr_location,row_hit_seq_lat,row_miss_seq_lat,mixed_exact_cycles,conflict_exact_cycles\n");
    uint64_t mixed_legacy = 0, conflict_legacy = 0, mixed_exact = 0, conflict_exact = 0;
    for (size_t i = 0; i < sample_count && !stopped; i++) {
        sample_t *s = &samples[i];
        verify_sample(s, checks, "before");
        uint64_t mixed = measure_hit(s, repeats);
        if (stopped) break;
        uint64_t conflict = measure_conflict(s, repeats);
        if (stopped) break;
        verify_sample(s, checks, "after");
        for (int j = 0; j <= SEQUENCE; j++)
            fprintf(addresses, "%d,%d,%d,0x%" PRIx64 "\n", s->position, s->sample, j, s->pa[j]);
        uint64_t a = mixed / repeats / SEQUENCE, b = conflict / repeats / SEQUENCE;
        double divisor = (double)repeats * SEQUENCE;
        fprintf(raw, "%d,%d,%d,%" PRIu64 ",%" PRIu64 ",%.9f,%.9f,%" PRIu64 ",%" PRIu64 "\n",
                s->position, s->sample, repeats, mixed, conflict, mixed / divisor, conflict / divisor, a, b);
        mixed_legacy += a; conflict_legacy += b;
        mixed_exact += mixed; conflict_exact += conflict;
        if (s->sample == pairs - 1) {
            fprintf(summary, "%d,%" PRIu64 ",%" PRIu64 ",%.9f,%.9f\n", s->position,
                    mixed_legacy / pairs, conflict_legacy / pairs,
                    mixed_exact / divisor / pairs, conflict_exact / divisor / pairs);
            printf("Position %d/19: mixed=%" PRIu64 ", conflict-only=%" PRIu64 " TSC cycles/access\n",
                   s->position, mixed_legacy / pairs, conflict_legacy / pairs);
            fflush(raw); fflush(addresses); fflush(checks); fflush(summary);
            mixed_legacy = conflict_legacy = mixed_exact = conflict_exact = 0;
        }
    }
    fclose(raw); fclose(addresses); fclose(checks); fclose(summary);
    for (int i = 0; i < chunk_count; i++) munmap(chunks[i].va, chunks[i].size);
    free(samples); free(candidates); free(chunks); free(blocks); free(lookup); close(pagemap_fd);
    return stopped ? 130 : 0;
}
