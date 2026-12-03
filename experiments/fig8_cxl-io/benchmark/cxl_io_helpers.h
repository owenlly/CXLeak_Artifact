#ifndef CXL_IO_HELPERS_H
#define CXL_IO_HELPERS_H

#include "cxl_io_test.h"

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

int parse_u64(const char *s, uint64_t *out);
int parse_width(const char *s, size_t *width);
int parse_pattern(const char *s, int *pattern);
int parse_rw_mode(const char *s, int *rw_mode);
int parse_int_list(const char *str, int *out, int max_count);
int parse_args(int argc, char **argv, options_t *opts);
void usage(FILE *stream, const char *prog);
int print_configuration(const options_t *opts);

int open_checked(const char *path, int flags);
int pread_exact(int fd, void *buf, size_t count, off_t offset, const char *what);
int build_config_path(char *buf, size_t buf_len, const char *bdf);
int build_resource_path(char *buf, size_t buf_len, const char *bdf, unsigned int bar_index);

int build_chasing_index(uint64_t *idx, uint64_t count, int pattern);
int pin_to_core(int core_id);
void *alloc_on_node(size_t size, int node);
const char *rw_mode_to_str(int rw_mode);

static inline uint64_t load_le_value(const uint8_t *buf, size_t width)
{
    uint64_t value = 0;
    size_t i;

    for (i = 0; i < width; i++) {
        value |= ((uint64_t)buf[i]) << (i * 8);
    }

    return value;
}

static inline uint64_t mmio_read_width(const volatile void *addr, size_t width)
{
    switch (width) {
    case 1:
        return *(const volatile uint8_t *)addr;
    case 2:
        return *(const volatile uint16_t *)addr;
    case 4:
        return *(const volatile uint32_t *)addr;
    case 8:
        return *(const volatile uint64_t *)addr;
    default:
        return UINT64_MAX;
    }
}

static inline uint64_t rdtscp_ordered(void)
{
    uint32_t lo;
    uint32_t hi;

    __asm__ __volatile__(
        "lfence\n\t"
        "rdtscp\n\t"
        "lfence\n\t"
        : "=a"(lo), "=d"(hi)
        :
        : "rcx", "memory");

    return ((uint64_t)hi << 32) | lo;
}

static inline uint64_t gettime_ns(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static inline void sfence(void)
{
    __asm__ __volatile__("sfence" ::: "memory");
}

static inline void clflush(const void *addr)
{
    __asm__ __volatile__("clflushopt (%0)" ::"r"(addr) : "memory");
}

static inline void clwb(const void *addr)
{
    __asm__ __volatile__("clwb (%0)" ::"r"(addr) : "memory");
}

static inline void msleep(unsigned int ms)
{
    struct timespec req;

    if (ms == 0) {
        return;
    }

    req.tv_sec = ms / 1000U;
    req.tv_nsec = (long)(ms % 1000U) * 1000000L;
    while (nanosleep(&req, &req) != 0) {
        if (errno != EINTR) {
            break;
        }
    }
}

#endif
