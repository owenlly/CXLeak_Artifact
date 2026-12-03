import os
import shutil
import time
import psutil
import signal
import numpy as np
from multiprocessing import Process
import subprocess

def run_proc(cmd_name):
    p = psutil.Process()
    os.system(cmd_name)
    print('Run child process %s (%s)...' % (cmd_name, os.getpid()))

mem_dev = "cxl" # "cxl" or "dimm"
node_id = 2 if mem_dev == "cxl" else 0

channel = "single" # "single" or "dual" 
stride_size = 128 if channel == "single" else 64

if stride_size == 128:
    channel_num = 0
elif stride_size == 64:
    channel_num = 1 # 0 or 1

# Compile the amplifier
amplifier_thread_num = 8
amplifier_compile_cmd = (
    f"gcc ../user_amplifier.c -o ../user_amplifier "
    f"-DCHANNEL_NUM={channel_num} -DNUMA_NODE={node_id} -DTHREAD_NUM={amplifier_thread_num} -DSTRIDE_SIZE={stride_size} "
    f"-lnuma -fopenmp"
)
amplifier_compile = Process(target=run_proc, args=(amplifier_compile_cmd,))
amplifier_compile.start()
amplifier_compile.join()

# Run the amplifier
amplifier_run_cmd = f"taskset -c 0-{amplifier_thread_num-1} ../user_amplifier"
amplifier_run = Process(target=run_proc, args=(amplifier_run_cmd,))
amplifier_run.start()
time.sleep(10)

# Compile and run the user reader
user_reader_cmd = (
    f"gcc ../user_reader.c -o ../user_reader "
    f"-DCHANNEL_NUM={channel_num} -DNUMA_NODE={node_id} -DSTRIDE_SIZE={stride_size} -DSCAN_DELAY_S=40 "
    f"-lnuma && "
    f"taskset -c {amplifier_thread_num} ../user_reader > ./results.csv"
)
user_reader = Process(target=run_proc, args=(user_reader_cmd,))

site = "https://youtube.com/"
chrome_cmd = (
    f"timeout 18s numactl --physcpubind={amplifier_thread_num+1} --membind={node_id} google-chrome "
    f"--headless --new-window --incognito --enable-unsafe-swiftshader "
    f"--disable-gpu --disable-application-cache --disable-notifications "
    f"--disable-audio-output --log-level=3 {site}"
)

user_reader.start()
time.sleep(3)
for i in range(0, 2):
    print("round: "+str(i))
    chrome = Process(target=run_proc, args=(chrome_cmd,))
    chrome.start()
    chrome.join()
    time.sleep(1)
user_reader.join()

try:
    subprocess.run(["pkill", "-f", "user_amplifier"], check=True)
    print("Amplifier process killed.")
except subprocess.CalledProcessError:
    print("No matching process found.")
amplifier_run.join()


plot_cmd = f"python3 ./plot.py"
plot = Process(target=run_proc, args=(plot_cmd,))
plot.start()
plot.join()