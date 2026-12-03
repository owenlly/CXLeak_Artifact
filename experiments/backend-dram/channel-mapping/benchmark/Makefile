CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -std=c11
LDLIBS = -lnuma -pthread

all: channel

channel: channel.c

.PHONY: all clean
clean:
	rm -f channel
