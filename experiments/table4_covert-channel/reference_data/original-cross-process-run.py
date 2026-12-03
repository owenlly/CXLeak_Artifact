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
    
# sender_node_id = 2
sender_thread_num = 20
# sender_msg_size = 2048
# sender_block_num = 2048
sender_compile_cmd = f"gcc ./sender.c -o ./sender -lnuma -fopenmp -DTHREAD_NUM={sender_thread_num}"
sender_compile = Process(target=run_proc, args=(sender_compile_cmd,))
sender_compile.start()
sender_compile.join()

# receiver_node_id = 2
# receiver_time_slot_us = 2
# receiver_scan_time_s = 4
receiver_compile_cmd = f"gcc ./receiver.c -o ./receiver -lnuma"
receiver_compile = Process(target=run_proc, args=(receiver_compile_cmd,))
receiver_compile.start()
receiver_compile.join()

interpreter_log_path = "./interpreter.log"
if os.path.exists(f"{interpreter_log_path}"):
    os.remove(interpreter_log_path)
open(interpreter_log_path, 'a').close()

i = 1
while(True):
    print(f"\n===== Trial {i} =====")
    
    sender_run_cmd = f"taskset -c 0-{sender_thread_num - 1} ./sender"
    sender_run = Process(target=run_proc, args=(sender_run_cmd,))
    receiver_run_cmd = f"taskset -c 30 ./receiver > ./receiver_signal.log"
    receiver_run = Process(target=run_proc, args=(receiver_run_cmd,))
    
    sender_run.start()
    time.sleep(5.5)
    receiver_run.start()
    sender_run.join()
    receiver_run.join()

    plot_run_cmd = f"python3 ./interpreter.py >> {interpreter_log_path}"
    # plot_run_cmd = f"python3 ./interpreter.py"
    plot_run = Process(target=run_proc, args=(plot_run_cmd,))
    plot_run.start()
    plot_run.join()
    
    # break
    
    with open(interpreter_log_path, 'r') as f:
        content = f.read()
        success_count = content.count("Success")
        print(f"Current Success Count: {success_count}")
        if success_count >= 10:
            print(f"Success count reached {success_count}. Exiting...")
            break

    i += 1

