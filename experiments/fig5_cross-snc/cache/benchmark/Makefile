CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -Werror -std=gnu11 -march=native

all: pointer_chase

pointer_chase: pointer_chase.c
	$(CC) $(CFLAGS) -o $@ $< -lnuma

clean:
	rm -f pointer_chase

.PHONY: all clean
