CC      = gcc
CFLAGS  = -O2 -Wall -Wextra -march=native -mavx2 -mavx512f -std=gnu11
LDFLAGS = -lpthread -lnuma -lrt

TARGET  = bandwidth-bandwidth
SRC     = bandwidth-bandwidth.c helpers.c

.PHONY: all clean

all: $(TARGET)

$(TARGET): $(SRC) bandwidth-bandwidth.h
	$(CC) $(CFLAGS) -o $@ $(SRC) $(LDFLAGS)

clean:
	rm -f $(TARGET)
