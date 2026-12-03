import matplotlib.pyplot as plt
import pandas as pd
import Levenshtein

def parse_log_file(log_file):
    times_ms = []
    latencies_cycles = []
    first_time_ns = None

    with open(log_file, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                parts = line.split(" ns: ")
                if len(parts) != 2:
                    print(f"Warning: Skipping malformed line (unexpected format): {line}")
                    continue
                
                time_ns_str = parts[0]
                latency_part = parts[1].split(" cycles")
                if len(latency_part) < 1:
                    print(f"Warning: Skipping malformed line (missing 'cycles'): {line}")
                    continue
                latency_cycles_str = latency_part[0]
                
                time_ns = float(time_ns_str)
                latency_cycles = float(latency_cycles_str)

                if first_time_ns is None:
                    first_time_ns = time_ns
                    times_ms.append(0.0)
                else:
                    offset_ns = time_ns - first_time_ns
                    times_ms.append(offset_ns / 1_000_000.0)
                
                latencies_cycles.append(latency_cycles)
            except ValueError:
                print(f"Warning: Skipping malformed line (ValueError): {line}")
                continue
    
    if not times_ms or not latencies_cycles:
        print("No data found or read from the log file.")
        return None

    df = pd.DataFrame({
        'time_ms': times_ms,
        'latency_cycles': latencies_cycles
    })
    return df

def plot_raw(df, output_filename):
    
    plt.figure(figsize=(10, 4)) # Keep existing figsize
    plt.plot(df['time_ms'], df['latency_cycles'], marker='o', linestyle='-')
    
    plt.xlabel("Time (ms)")
    plt.ylabel("Latency (cycles)")
    plt.ylim(0, 1000)  # Set y-axis limits from 0 to 1000 cycles
    plt.grid(True)
    
    # Save the plot to a file
    plt.savefig(output_filename)
    print(f"Plot saved to {output_filename}")

def plot_binary(df, output_filename, threshold):
    
    latency_list = df['latency_cycles'].tolist()
    latency_binary_list = [1 if lat > threshold else 0 for lat in latency_list]
    df['latency_binary'] = latency_binary_list
    
    # Save the binary data to a new log file
    binary_log_filename = "receiver_signal_binary.log"
    with open(binary_log_filename, 'w') as f:
        for index, row in df.iterrows():
            f.write(f"{row['time_ms']:.6f} ms: {row['latency_binary']:.0f}\n")
            
    print(f"Binary log saved to {binary_log_filename}")
    plt.figure(figsize=(10, 4)) # Keep existing figsize
    plt.plot(df['time_ms'], df['latency_binary'], marker='o', linestyle='-')
    
    plt.xlabel("Time (ms)")
    plt.ylabel("Latency (cycles)")
    plt.ylim(-0.5, 1.5)  # Set y-axis limits from 0 to 1000 cycles
    plt.grid(True)
    
    # Save the plot to a file
    plt.savefig(output_filename)
    print(f"Plot saved to {output_filename}")
    return df

def interpreter(binary_signal_df, bit_length, offset):
    binary_signal_list = binary_signal_df['latency_binary'].tolist()
    
    hi_count = 0
    lo_count = 0
    
    min_count = bit_length - offset
    max_count = bit_length + offset
    
    decode_buffer = []
    time_buffer = []
    
    for idx, bit in enumerate(binary_signal_list):
        bit_str = str(bit)

        if lo_count > max_count:
            lo_count = 0
        if hi_count > max_count:
            hi_count = 0

        # Handle High ('1')
        if bit_str == '1':
            lo_count = 0
            hi_count += 1
        
        if hi_count >= min_count:
            decode_buffer.append('1')
            time_buffer.append(binary_signal_df.iloc[idx]['time_ms'])
            hi_count = 0  # Reset after confirmation

        # Handle Low ('0')
        if bit_str == '0':
            hi_count = 0
            lo_count += 1
            
        if lo_count >= min_count:
            decode_buffer.append('0')
            time_buffer.append(binary_signal_df.iloc[idx]['time_ms'])
            lo_count = 0  # Reset after confirmation

    return decode_buffer, time_buffer

def interpreter_tolerance(binary_signal_df, bit_length, offset, tolerance):
    binary_signal_list = binary_signal_df['latency_binary'].tolist()
    
    hi_count = 0
    lo_count = 0
    
    hi_noise = 0 
    lo_noise = 0

    min_count = bit_length - offset
    max_count = bit_length + offset
    
    decode_buffer = []
    time_buffer = []
    
    for idx, bit in enumerate(binary_signal_list):
        bit_str = str(bit)

        if lo_count > max_count:
            lo_count = 0
        if hi_count > max_count:
            hi_count = 0
            
        if bit_str == '1':
            if lo_count > 0: 
                lo_noise += 1
                if lo_noise > tolerance:
                    lo_count = 0
                    lo_noise = 0
                    hi_count += 1
            else:
                hi_count += 1
                hi_noise = 0

        elif bit_str == '0':
            if hi_count > 0:
                hi_noise += 1
                if hi_noise > tolerance:
                    hi_count = 0
                    hi_noise = 0
                    lo_count += 1
            else:
                lo_count += 1
                lo_noise = 0
        
        if hi_count >= min_count:
            decode_buffer.append('1')
            time_buffer.append(binary_signal_df.iloc[idx]['time_ms'])
            hi_count = 0
            hi_noise = 0
            lo_count = 0

        if lo_count >= min_count:
            decode_buffer.append('0')
            time_buffer.append(binary_signal_df.iloc[idx]['time_ms'])
            lo_count = 0
            lo_noise = 0
            hi_count = 0

    return decode_buffer, time_buffer

def calc_error_rate_levenshtein(sent, received):
    distance = Levenshtein.distance(sent, received)
    
    error_rate = distance / len(sent)
    return error_rate, distance

def analyze_signal(binary_signal_df, header_msg, tail_msg, sent_msg, bit_length, offset):
    # binary_signal_list = binary_signal_df['latency_binary'].tolist()
    
    # Decode Message
    decode_buffer, time_buffer = interpreter(binary_signal_df, bit_length, offset)
    # decode_buffer, time_buffer = interpreter_tolerance(binary_signal_df, bit_length, offset, 1)
    decoded_msg = "".join(decode_buffer)
    begin_index = decoded_msg.find("".join(header_msg))
    end_index = decoded_msg.rfind("".join(tail_msg))
    print(f"begin_index: {begin_index}, end_index: {end_index}, length: {len(decoded_msg)}")
    if begin_index == -1 or end_index == -1 or end_index <= begin_index:
        # print("Failed to locate valid message boundaries in the decoded signal.")
        return -1, 0.0, 1.0, bit_length, offset
    received_msg = decoded_msg[begin_index + len(header_msg): end_index]
    
    # Calculate Bandwidth
    begin_time = time_buffer[begin_index]
    end_time = time_buffer[end_index]
    duration_s = (end_time - begin_time) / 1000.0
    # print(f"begin_time: {begin_time}, end_time: {end_time}, duration_s: {duration_s}")
    bandwidth_bps = len(received_msg) / duration_s
    
    # Calculate Error Rate
    error_rate = calc_error_rate_levenshtein(sent_msg, received_msg)
    
    # print(f"Original Message: {sent_msg}")
    # print(f"Decoded Message:  {received_msg}")
    print(f"Bandwidth: {bandwidth_bps:.2f} bps over {duration_s:.2f} seconds")
    print(f"Levenshtein Error Rate: {error_rate[0]*100:.2f}%, Distance: {error_rate[1]}")
    return 1, bandwidth_bps, error_rate[0], bit_length, offset

if __name__ == "__main__":
    print("\n===== Covert Channel Single Bit Interpreter =====")
    with open("msg_2048_random.txt", "r") as f:
        sent_msg = f.read().strip()
    header_msg = ["1","0","1","0","1","0","1","0","1","0","1","0"]
    tail_msg = ["1","1","0","0","1","1","0","0","1","1","0","0"]
       
    log_file_path = "receiver_signal.log"
    latency_signal_df = parse_log_file(log_file_path)
    
    # Plot Raw Signal
    plot_raw(latency_signal_df, "covert-channel.pdf")
    
    # Convert to Binary Signal
    threshold = 400
    binary_signal_df = plot_binary(latency_signal_df, "covert-channel_binary.pdf", threshold)
    
    # Analyze Signal
    report_error_rate = 1.0
    report_bandwidth = 0.0
    report_bit_length = 0
    report_bit_offset = 0
    bit_length_list = [1, 2, 3, 4]
    bit_offset_list = list(range(1, 3))
    for bit_length in bit_length_list:
        for bit_offset in bit_offset_list:
            if bit_length - bit_offset <= 0:
                continue
            print(f"\nAnalyzing with bit length: {bit_length}, offset: {bit_offset}")
            ret, bandwidth_bps, error_rate, bit_length, bit_offset = analyze_signal(binary_signal_df, header_msg, tail_msg, sent_msg, bit_length, bit_offset)
            if ret == -1:
                # print(f"Failed!\n")
                continue
            else:
                # print(f"Success!\n")
                if error_rate < report_error_rate:
                    report_error_rate = error_rate
                    report_bandwidth = bandwidth_bps
                    report_bit_length = bit_length
                    report_bit_offset = bit_offset
    
    if report_error_rate < 1.0:
        print(f"Success - Bandwidth: {report_bandwidth:.2f} bps, Lowest Error Rate: {report_error_rate*100:.2f}%, Bit Length: {report_bit_length}, Bit Offset: {report_bit_offset}")
    else:
        print("Fail - Failed to decode the message correctly.")
    
    print("===== Interpreter Finished =====\n")
    
