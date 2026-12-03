CC      = gcc
CFLAGS  = -O2 -Wall -Wextra -march=native -mavx2 -mavx512f -std=gnu11
LDFLAGS = -lpthread -lnuma -lrt

TARGET  = bandwidth-latency
SRC     = bandwidth-latency.c helpers.c

.PHONY: all clean

all: $(TARGET)

$(TARGET): $(SRC) bandwidth-latency.h
	$(CC) $(CFLAGS) -o $@ $(SRC) $(LDFLAGS)

clean:
	rm -f $(TARGET)
