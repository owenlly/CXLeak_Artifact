#define _GNU_SOURCE
#include <errno.h>
#include <getopt.h>
#include <inttypes.h>
#include <limits.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <numaif.h>

typedef struct {
    uint32_t next;
    unsigned char padding[60];
} cache_line;

_Static_assert(sizeof(cache_line) == 64, "one link must occupy one cache line");

static volatile uint32_t final_index;

static void die(const char *message) {
    perror(message);
    exit(EXIT_FAILURE);
}

static unsigned long parse_unsigned(const char *text, const char *name) {
    char *end;
    errno = 0;
    unsigned long value = strtoul(text, &end, 10);
    if (errno || end == text || *end != '\0') {
        fprintf(stderr, "invalid %s: %s\n", name, text);
        exit(EXIT_FAILURE);
    }
    return value;
}

static uint64_t random_next(uint64_t *state) {
    uint64_t x = *state;
    x ^= x >> 12;
    x ^= x << 25;
    x ^= x >> 27;
    *state = x;
    return x * UINT64_C(2685821657736338717);
}

static uint64_t nanoseconds(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &now) != 0)
        die("clock_gettime");
    return (uint64_t)now.tv_sec * UINT64_C(1000000000) + (uint64_t)now.tv_nsec;
}

static uint32_t chase(const cache_line *lines, uint32_t index, uint64_t steps) {
    for (uint64_t i = 0; i < steps; ++i)
        index = lines[index].next;
    final_index = index;
    return index;
}

static void verify_pages_on_node(void *mapping, size_t bytes, int node) {
    const size_t page_size = (size_t)sysconf(_SC_PAGESIZE);
    if (!page_size || bytes % page_size != 0) {
        fprintf(stderr, "invalid page size or allocation length\n");
        exit(EXIT_FAILURE);
    }
    void *pages[1024];
    int status[1024];
    const size_t page_count = bytes / page_size;
    for (size_t first = 0; first < page_count; first += 1024) {
        size_t batch = page_count - first;
        if (batch > 1024)
            batch = 1024;
        for (size_t i = 0; i < batch; ++i)
            pages[i] = (char *)mapping + (first + i) * page_size;
        if (move_pages(0, (unsigned long)batch, pages, NULL, status, 0) != 0)
            die("move_pages placement query");
        for (size_t i = 0; i < batch; ++i) {
            if (status[i] != node) {
                fprintf(stderr, "page %zu is on node %d, expected node %d\n",
                        first + i, status[i], node);
                exit(EXIT_FAILURE);
            }
        }
    }
}

static double huge_mib_for_mapping(const void *mapping) {
    FILE *smaps = fopen("/proc/self/smaps", "r");
    if (!smaps)
        die("open /proc/self/smaps");
    uintptr_t target = (uintptr_t)mapping;
    char line[512];
    int in_mapping = 0;
    double huge_mib = 0.0;
    while (fgets(line, sizeof(line), smaps)) {
        unsigned long begin, end, kib;
        if (sscanf(line, "%lx-%lx", &begin, &end) == 2) {
            in_mapping = target >= begin && target < end;
        } else if (in_mapping && sscanf(line, "AnonHugePages: %lu kB", &kib) == 1) {
            huge_mib = (double)kib / 1024.0;
            break;
        }
    }
    fclose(smaps);
    return huge_mib;
}

static int compare_double(const void *left, const void *right) {
    double a = *(const double *)left;
    double b = *(const double *)right;
    return (a > b) - (a < b);
}

int main(int argc, char **argv) {
    int cpu = -1, node = -1;
    unsigned long size_mib = 0;
    static const struct option options[] = {
        {"cpu", required_argument, NULL, 'c'},
        {"node", required_argument, NULL, 'n'},
        {"size-mib", required_argument, NULL, 's'},
        {NULL, 0, NULL, 0},
    };
    int opt;
    while ((opt = getopt_long(argc, argv, "", options, NULL)) != -1) {
        if (opt == 'c') cpu = (int)parse_unsigned(optarg, "cpu");
        else if (opt == 'n') node = (int)parse_unsigned(optarg, "node");
        else if (opt == 's') size_mib = parse_unsigned(optarg, "size-mib");
        else return EXIT_FAILURE;
    }
    if (optind != argc || cpu < 0 || cpu >= CPU_SETSIZE || node < 0 || node >= 64 ||
        size_mib == 0 || size_mib > SIZE_MAX / (1024UL * 1024UL) ||
        (size_mib * 1024UL * 1024UL / sizeof(cache_line)) > UINT32_MAX) {
        fprintf(stderr, "usage: %s --cpu N --node N --size-mib N\n", argv[0]);
        return EXIT_FAILURE;
    }

    cpu_set_t affinity;
    CPU_ZERO(&affinity);
    CPU_SET(cpu, &affinity);
    if (sched_setaffinity(0, sizeof(affinity), &affinity) != 0)
        die("sched_setaffinity");

    const size_t bytes = size_mib * 1024UL * 1024UL;
    const size_t count = bytes / sizeof(cache_line);
    cache_line *lines = mmap(NULL, bytes, PROT_READ | PROT_WRITE,
                             MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (lines == MAP_FAILED)
        die("mmap");
    unsigned long nodemask = 1UL << (unsigned int)node;
    if (mbind(lines, bytes, MPOL_BIND, &nodemask, sizeof(nodemask) * CHAR_BIT, 0) != 0)
        die("mbind");
    if (madvise(lines, bytes, MADV_HUGEPAGE) != 0)
        die("madvise hugepages");
    memset(lines, 0, bytes);

    uint32_t *order = malloc(count * sizeof(*order));
    if (!order)
        die("malloc permutation");
    for (size_t i = 0; i < count; ++i)
        order[i] = (uint32_t)i;
    uint64_t state = UINT64_C(0x9e3779b97f4a7c15) ^ (uint64_t)size_mib;
    for (size_t i = count - 1; i > 0; --i) {
        size_t j = random_next(&state) % (i + 1);
        uint32_t saved = order[i];
        order[i] = order[j];
        order[j] = saved;
    }
    for (size_t i = 0; i < count; ++i)
        lines[order[i]].next = order[(i + 1) % count];
    uint32_t index = order[0];
    free(order);

    verify_pages_on_node(lines, bytes, node);
    const double huge_mib = huge_mib_for_mapping(lines);
    index = chase(lines, index, 2 * count);
    uint64_t steps = 2 * count;
    if (steps < UINT64_C(2000000))
        steps = UINT64_C(2000000);
    double samples[3];
    for (size_t rep = 0; rep < 3; ++rep) {
        uint64_t begin = nanoseconds();
        index = chase(lines, index, steps);
        uint64_t end = nanoseconds();
        samples[rep] = (double)(end - begin) / (double)steps;
    }
    verify_pages_on_node(lines, bytes, node);
    qsort(samples, 3, sizeof(samples[0]), compare_double);
    printf("size_mib,cpu,node,anon_huge_mib,latency_ns,latency_min_ns,latency_max_ns,steps_per_rep\n");
    printf("%lu,%d,%d,%.2f,%.4f,%.4f,%.4f,%" PRIu64 "\n",
           size_mib, cpu, node, huge_mib, samples[1], samples[0], samples[2], steps);
    if (munmap(lines, bytes) != 0)
        die("munmap");
    return EXIT_SUCCESS;
}
