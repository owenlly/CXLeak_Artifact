CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -std=c11
LDFLAGS ?= -lpthread -lnuma

TARGET = cxl_io_test
SRC = cxl_io_test.c cxl_io_helpers.c

all: $(TARGET)

$(TARGET): $(SRC) cxl_io_test.h cxl_io_helpers.h
	$(CC) $(CFLAGS) -o $@ $(SRC) $(LDFLAGS)

clean:
	rm -f $(TARGET)
