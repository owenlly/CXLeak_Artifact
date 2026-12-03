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
#define MIN_BASES 32
#define FIRST_BIT 6
#define LAST_BIT 36

typedef struct { uint64_t pa; unsigned char *va; bool keep; } block_t;
typedef struct { void *va; size_t size; } chunk_t;
typedef struct { int bit, row_bit; uint64_t pa[5]; unsigned char *va[5]; } sample_t;
static volatile sig_atomic_t stopped;
static uint64_t rng = 0xc81ea2027ULL;
static int pagemap_fd, cpu_id, node_id, row_bit, col_bit;
static size_t block_count, lookup_count;
static block_t *blocks;
static uint32_t *lookup;
static FILE *coverage, *raw;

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
static int anchor(int bit) { return bit == row_bit ? 30 : row_bit; }
static bool eligible(block_t *b, int bit, bool complete) {
    uint64_t mask = 1ULL << bit;
    if (!find_address(b->pa ^ mask)) return false;
    if (!complete) return true;
    uint64_t row = 1ULL << anchor(bit);
    return find_address(b->pa ^ row) && find_address(b->pa ^ row ^ mask);
}
static bool report_coverage(size_t allocated_gib) {
    bool ready = true;
    size_t high = 0;
    for (int bit = FIRST_BIT; bit <= LAST_BIT; bit++) {
        size_t singles = 0, complete = 0;
        for (size_t j = 0; j < block_count; j++) {
            singles += eligible(&blocks[j], bit, false);
            complete += eligible(&blocks[j], bit, true);
        }
        fprintf(coverage, "%zu,%zu,%d,%zu,%zu\n", allocated_gib, block_count, bit, singles, complete);
        if (complete < MIN_BASES) ready = false;
        if (bit == LAST_BIT) high = complete;
    }
    fflush(coverage);
    printf("Allocated %zu GiB; indexed %zu contiguous 2 MiB blocks; PA%d eligible bases: %zu\n",
           allocated_gib, block_count, LAST_BIT, high);
    return ready;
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
static void verify_sample(sample_t *s) {
    void *pages[5]; int status[5];
    for (int i = 0; i < 5; i++) {
        if (physical(s->va[i]) != s->pa[i]) { fprintf(stderr, "Physical page moved during measurement\n"); exit(1); }
        pages[i] = (void *)((uintptr_t)s->va[i] & ~(PAGE - 1));
    }
    if (numa_move_pages(0, 5, pages, NULL, status, 0)) fail("query NUMA placement");
    for (int i = 0; i < 5; i++)
        if (status[i] != node_id) { fprintf(stderr, "Wrong NUMA node: %d\n", status[i]); exit(1); }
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
static double measure_pair(void *a, void *b, int repeats) {
    (void)*(volatile uint64_t *)a; (void)*(volatile uint64_t *)b;
    flush(a); flush(b);
    uint64_t sum = 0;
    for (int i = 0; i < repeats && !stopped; i++) {
        serialize(); fence();
        uint64_t begin = ticks();
        (void)*(volatile uint64_t *)a;
        (void)*(volatile uint64_t *)b;
        fence();
        uint64_t finish = ticks();
        sum += finish - begin;
        flush(a); flush(b);
    }
    return (double)sum / repeats / 2.0;
}
int main(int argc, char **argv) {
    const char *out = NULL;
    uint64_t start = 0, end = 0;
    int max_gib = 240, pairs = 100, repeats = 5000;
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
        numa_available() < 0 || node_id > numa_max_node() ||
        max_gib < 2 || max_gib > 240 || max_gib % 2 || pairs < 10 || pairs > 1000 ||
        repeats < 100 || repeats > 100000 || row_bit < 21 - 3 || row_bit > 29 ||
        col_bit < 6 || col_bit >= 18 || start >= end || end > (1ULL << 44) ||
        start % HUGE || end % HUGE) { fprintf(stderr, "Invalid configuration\n"); return 2; }
    setvbuf(stdout, NULL, _IOLBF, 0);
    signal(SIGINT, on_signal); signal(SIGTERM, on_signal);
    cpu_set_t set; CPU_ZERO(&set); CPU_SET(cpu_id, &set);
    if (sched_setaffinity(0, sizeof(set), &set)) fail("CPU affinity");
    pagemap_fd = open("/proc/self/pagemap", O_RDONLY);
    if (pagemap_fd < 0) fail("open pagemap");
    size_t max_blocks = ((size_t)max_gib * GIB) / HUGE;
    blocks = calloc(max_blocks, sizeof(*blocks));
    lookup_count = end / HUGE;
    lookup = calloc(lookup_count, sizeof(*lookup));
    chunk_t *chunks = calloc(max_gib / 2, sizeof(*chunks));
    if (!blocks || !lookup || !chunks) fail("metadata allocation");
    char path[PATH_MAX];
    if (snprintf(path, sizeof(path), "%s/coverage.csv", out) >= (int)sizeof(path)) return 2;
    coverage = fopen(path, "wx"); if (!coverage) fail("coverage.csv");
    fprintf(coverage, "allocated_gib,indexed_2m_blocks,bit,single_eligible_bases,complete_eligible_bases\n");
    int chunk_count = 0;
    bool covered = false;
    while (chunk_count < max_gib / 2 && !stopped) {
        void *p = allocate_chunk(CHUNK, start, end);
        chunks[chunk_count++] = (chunk_t){p, CHUNK};
        covered = report_coverage(chunk_count * 2);
        if (covered) break;
    }
    fclose(coverage);
    printf("Coverage phase complete: all_bits_have_32_bases=%s\n", covered ? "true" : "false");
    if (stopped) return 130;
    sample_t *samples = calloc((size_t)pairs * (LAST_BIT - FIRST_BIT + 1), sizeof(*samples));
    uint32_t *candidates = malloc(block_count * sizeof(*candidates));
    if (!samples || !candidates) fail("sample allocation");
    size_t n_samples = 0;
    for (int bit = FIRST_BIT; bit <= LAST_BIT; bit++) {
        size_t count = 0;
        for (size_t j = 0; j < block_count; j++) if (eligible(&blocks[j], bit, true)) candidates[count++] = j;
        if (count < MIN_BASES) { printf("PA%d: insufficient address coverage (%zu bases)\n", bit, count); continue; }
        for (int j = 0; j < pairs; j++) {
            sample_t *s = &samples[n_samples++];
            s->bit = bit; s->row_bit = anchor(bit);
            block_t *b = &blocks[candidates[random64() % count]];
            uint64_t offset = (random64() % (HUGE / 64)) * 64;
            if (bit < 21) offset &= ~(1ULL << bit);
            s->pa[0] = b->pa + offset;
            s->pa[1] = s->pa[0] ^ (1ULL << bit);
            s->pa[2] = s->pa[0] ^ (1ULL << s->row_bit);
            s->pa[3] = s->pa[2] ^ (1ULL << bit);
            s->pa[4] = s->pa[0] ^ (1ULL << col_bit);
            for (int k = 0; k < 5; k++) {
                s->va[k] = find_address(s->pa[k]);
                if (!s->va[k]) { fprintf(stderr, "Missing selected address\n"); return 1; }
                blocks[lookup[s->pa[k] / HUGE] - 1].keep = true;
            }
        }
    }
    size_t kept = 0;
    for (size_t j = 0; j < block_count; j++) {
        if (blocks[j].keep) {
            if (mlock(blocks[j].va, HUGE)) fail("mlock selected block");
            kept++;
        } else {
            if (madvise(blocks[j].va, HUGE, MADV_DONTNEED)) fail("release unused block");
            lookup[blocks[j].pa / HUGE] = 0;
        }
    }
    printf("Retained %zu MiB for %zu samples; released other indexed blocks\n", kept * 2, n_samples);
    snprintf(path, sizeof(path), "%s/allocation.json", out);
    FILE *allocation = fopen(path, "wx"); if (!allocation) fail("allocation.json");
    fprintf(allocation, "{\"allocated_gib\":%d,\"indexed_2m_blocks\":%zu,\"retained_mib\":%zu,\"all_bits_covered\":%s,\"samples\":%zu}\n",
            chunk_count * 2, block_count, kept * 2, covered ? "true" : "false", n_samples);
    fclose(allocation);
    snprintf(path, sizeof(path), "%s/pairs.csv", out);
    raw = fopen(path, "wx"); if (!raw) fail("pairs.csv");
    fprintf(raw, "bit,sample,row_anchor,column_anchor,pa_a,pa_single,pa_conflict,pa_combined,pa_hit,single_cycles,conflict_cycles,combined_cycles,hit_cycles,repeats,pfn_stable,node_verified\n");
    for (size_t i = 0; i < n_samples && !stopped; i++) {
        sample_t *s = &samples[i];
        verify_sample(s);
        int order[4] = {1,2,3,4};
        for (int j = 3; j > 0; j--) { int k = random64() % (j + 1); int t = order[j]; order[j] = order[k]; order[k] = t; }
        double result[5] = {0};
        for (int j = 0; j < 4 && !stopped; j++) result[order[j]] = measure_pair(s->va[0], s->va[order[j]], repeats);
        if (stopped) break;
        verify_sample(s);
        fprintf(raw, "%d,%zu,%d,%d,0x%" PRIx64 ",0x%" PRIx64 ",0x%" PRIx64 ",0x%" PRIx64 ",0x%" PRIx64 ",%.6f,%.6f,%.6f,%.6f,%d,1,1\n",
                s->bit, i % pairs, s->row_bit, col_bit, s->pa[0], s->pa[1], s->pa[2], s->pa[3], s->pa[4],
                result[1],result[2],result[3],result[4],repeats);
        if ((i + 1) % pairs == 0) {
            fflush(raw);
            printf("Completed PA%d: %d address sets x %d repetitions x 4 paired conditions\n", s->bit, pairs, repeats);
        }
    }
    fclose(raw);
    for (int i = 0; i < chunk_count; i++) munmap(chunks[i].va, chunks[i].size);
    free(samples); free(candidates); free(chunks); free(blocks); free(lookup); close(pagemap_fd);
    return stopped ? 130 : 0;
}
