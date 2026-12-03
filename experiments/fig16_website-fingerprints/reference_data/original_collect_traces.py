import os
import shutil
import time
import psutil
import signal
import numpy as np
from multiprocessing import Process

def run_proc(cmd_name):
    print('Run child process %s (%s)...' % (cmd_name, os.getpid()))
    p = psutil.Process()
    os.system(cmd_name)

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

user_reader_compile_cmd = (
    f"gcc ../user_reader.c -o ../user_reader "
    f"-DCHANNEL_NUM={channel_num} -DNUMA_NODE={node_id} -DSTRIDE_SIZE={stride_size} -DSCAN_DELAY_S=20 "
    f"-lnuma "
)
user_reader_compile = Process(target=run_proc, args=(user_reader_compile_cmd,))
user_reader_compile.start()
user_reader_compile.join()

# Read the list of websites from a file
with open('website_list_50.txt', 'r') as f:
    websites_list = [line.strip() for line in f.readlines()]
print(f"Total websites to visit: {len(websites_list)}") 
print(websites_list)

# Collect traces for each website
for website in websites_list:
    # Create a directory for the website's traces
    print(f"Visiting website: {website}")
    if channel == "single":
        channel_name = channel_num
    elif channel == "dual":
        channel_name = channel
    results_dir = f"./website_trace_dataset_{mem_dev}/channel_{channel_name}/{website.replace('https://', '').replace('/', '')}"
    os.makedirs(results_dir, exist_ok=True)
    trace_index_offset = len(os.listdir(results_dir))
    if trace_index_offset >= 200:
        print(f"Already collected 200 traces for {website}, skipping...")
        continue
    
    chrome_run_cmd = (
        f"timeout 18s numactl --physcpubind={amplifier_thread_num} --membind={node_id} google-chrome "
        f"--headless --new-window --incognito --enable-unsafe-swiftshader "
        f"--disable-gpu --disable-application-cache --disable-notifications "
        f"--disable-audio-output --log-level=3 {website}"
    )

    # Collect 200 traces per website
    i = trace_index_offset
    while i < 200:  
        user_reader_run_cmd = f"taskset -c {amplifier_thread_num+1} ../user_reader > {results_dir}/run_{i}.csv"
        user_reader_run = Process(target=run_proc, args=(user_reader_run_cmd,))
        
        chrome_run = Process(target=run_proc, args=(chrome_run_cmd,))
       
        user_reader_run.start()
        time.sleep(2)
        chrome_run.start()
        chrome_run.join()
        user_reader_run.join()
        
        time.sleep(2)
        i += 1

try:
    subprocess.run(["pkill", "-f", "user_amplifier"], check=True)
    print("Amplifier process killed.")
except subprocess.CalledProcessError:
    print("No matching process found.")
amplifier_run.join()

print("Trace collection completed.")
