CC = gcc
CFLAGS = -O0 -Wall -Wextra -std=gnu11 -DNUMA_NODE=2 -DCHANNEL_NUM=0 -DSTRIDE_SIZE=128

.PHONY: all clean
all: user_reader user_amplifier

user_reader: user_reader.c
	$(CC) $(CFLAGS) -DSCAN_DELAY_S=20 $< -o $@ -lnuma

user_amplifier: user_amplifier.c
	$(CC) $(CFLAGS) -DTHREAD_NUM=8 $< -o $@ -lnuma -fopenmp

clean:
	rm -f user_reader user_amplifier
