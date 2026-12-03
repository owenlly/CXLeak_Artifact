CC      = gcc
CFLAGS  = -O2 -Wall -Wextra -march=native -mavx2 -mavx512f -std=gnu11
LDFLAGS = -lpthread -lnuma -lrt

TARGET  = bandwidth-latency
SRC     = bandwidth-latency.c helpers.c

.PHONY: all clean

all: $(TARGET)

$(TARGET): $(SRC)
	$(CC) $(CFLAGS) -o $@ $^ $(LDFLAGS)

clean:
	rm -f $(TARGET)
