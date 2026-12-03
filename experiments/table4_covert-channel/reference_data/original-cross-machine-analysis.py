import pandas as pd
import re
import os
import matplotlib.pyplot as plt

indices = [2]
dfs = {}
avg_error_rates = []
min_error_rates = []
max_error_rates = []
avg_bandwidths = []

for i in indices:
    filename = f'rep_{i}.log'
    if not os.path.exists(filename):
        print(f"Warning: {filename} not found.")
        continue
        
    with open(filename, 'r') as f:
        lines = f.readlines()
        
    success_lines = [line.strip() for line in lines if 'Success' in line]
    
    if len(success_lines) != 10:
        print(f"Warning: {filename} has {len(success_lines)} success lines, expected 10.")
    
    data = []
    for line in success_lines:
        # Format: Success - Bandwidth: 7351.23 bps, Lowest Error Rate: 3.42%, Bit Length: 2, Bit Offset: 0
        match = re.search(r'Bandwidth:\s*([\d.]+)\s*bps,\s*Lowest Error Rate:\s*([\d.]+)%', line)
        if match:
            bandwidth = float(match.group(1))
            error_rate = float(match.group(2))
            data.append({'Bandwidth': bandwidth, 'Error Rate': error_rate})
            
    df = pd.DataFrame(data)
    dfs[i] = df
    print(f"--- DataFrame for rep_{i}.log ---")
    print(df)
    
    avg_bandwidth = df['Bandwidth'].mean()
    avg_error_rate = df['Error Rate'].mean()
    min_error_rate = df['Error Rate'].min()
    max_error_rate = df['Error Rate'].max()
    
    avg_error_rates.append(avg_error_rate)
    min_error_rates.append(min_error_rate)
    max_error_rates.append(max_error_rate)
    avg_bandwidths.append(avg_bandwidth / 1000.0)
    print(f"Average Bandwidth: {avg_bandwidth:.2f}")
    print(f"Average Error Rate: {avg_error_rate:.2f}%")
    print("\n")

