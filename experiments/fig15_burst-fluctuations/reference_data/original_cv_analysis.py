#!/usr/bin/env python3
import pandas as pd
import numpy as np
import os
from pathlib import Path
import matplotlib.pyplot as plt

SCRIPT_DIR = Path(__file__).resolve().parent

def calculate_cv(data):
    """Calculate Coefficient of Variation (CV)"""
    mean_val = np.mean(data)
    std_val = np.std(data)
    if mean_val == 0:
        return 0
    return std_val / mean_val

def calculate_tail_ratio(data):
    """Calculate Tail Latency Ratio (p95/p50)"""
    p95 = np.percentile(data, 95)
    p50 = np.percentile(data, 50)
    if p50 == 0:
        return 0
    return p95 / p50

def analyze_for_threads(mem_dev, channel, access_order="sequential"):
    """Analyze coefficient of variation for each thread"""
    base_path = SCRIPT_DIR / access_order / f"{mem_dev}_{channel}_channel"
    
    results = {}

    thread_dirs = sorted(
        (
            (int(thread_dir.name.split("_")[1]), thread_dir)
            for thread_dir in base_path.glob("threads_*")
            if thread_dir.is_dir() and thread_dir.name.split("_")[1].isdigit()
        ),
        key=lambda item: item[0],
    )
    if not thread_dirs:
        print(f"Warning: no thread directories found under {base_path}")
        return results

    for thread_num, thread_dir in thread_dirs:
            
        thread_cvs = []
        thread_tail_ratios = []
        
        # Find all run_*.csv files
        csv_files = sorted(thread_dir.glob("run_*.csv"))
        
        for csv_file in csv_files:
            try:
                # Read CSV file
                df = pd.read_csv(csv_file)
                
                # Calculate coefficient of variation for latency_ns
                if 'latency_ns' in df.columns:
                    latency_data = df['latency_ns'].values
                    cv = calculate_cv(latency_data)
                    tail_ratio = calculate_tail_ratio(latency_data)
                    thread_cvs.append(cv)
                    thread_tail_ratios.append(tail_ratio)
                    # print(f"Thread {thread_num}, {csv_file.name}: CV = {cv:.6f}")
                else:
                    print(f"Warning: latency_ns column not found in {csv_file}")
                    
            except Exception as e:
                print(f"Error processing {csv_file}: {e}")
        
        if thread_cvs:
            # Calculate average coefficient of variation for all runs of this thread
            avg_cv = np.mean(thread_cvs)
            avg_tail_ratio = np.mean(thread_tail_ratios)
            results[thread_num] = {
                'cvs': thread_cvs,
                'avg_cv': avg_cv,
                'tail_ratios': thread_tail_ratios,
                'avg_tail_ratio': avg_tail_ratio,
                'num_runs': len(thread_cvs)
            }
            print(f"Thread {thread_num}: Average CV = {avg_cv:.6f}, Average Tail Ratio = {avg_tail_ratio:.6f} (based on {len(thread_cvs)} runs)")
        else:
            print(f"Thread {thread_num}: No valid data found")
    
    return results

# def plot_cv_comparison(results_cxl_single, results_cxl_dual, results_dimm_single, results_dimm_dual):
#     """Plot CV comparison between single and dual channel"""
#     thread_nums = list(range(16))
#     cxl_single_avg_cvs = []
#     cxl_dual_avg_cvs = []
#     dimm_single_avg_cvs = []
#     dimm_dual_avg_cvs = []

#     for thread_num in thread_nums:
#         # Get average CV for CXL single channel
#         if thread_num in results_cxl_single:
#             cxl_single_avg_cvs.append(results_cxl_single[thread_num]['avg_cv'])
#         else:
#             cxl_single_avg_cvs.append(np.nan)

#         # Get average CV for CXL dual channel
#         if thread_num in results_cxl_dual:
#             cxl_dual_avg_cvs.append(results_cxl_dual[thread_num]['avg_cv'])
#         else:
#             cxl_dual_avg_cvs.append(np.nan)
        
#         # Get average CV for DIMM single channel
#         if thread_num in results_dimm_single:
#             dimm_single_avg_cvs.append(results_dimm_single[thread_num]['avg_cv'])
#         else:
#             dimm_single_avg_cvs.append(np.nan)
        
#         # Get average CV for DIMM dual channel
#         if thread_num in results_dimm_dual:
#             dimm_dual_avg_cvs.append(results_dimm_dual[thread_num]['avg_cv'])
#         else:
#             dimm_dual_avg_cvs.append(np.nan)

#     # Create the plot
#     plt.figure(figsize=(4, 2))
#     plt.plot(thread_nums, cxl_single_avg_cvs, 'b-o', label='CXL - SameCh Amp', linewidth=2, markersize=6)
#     plt.plot(thread_nums, cxl_dual_avg_cvs, 'r-s', label='CXL - MultiCh Amp', linewidth=2, markersize=6)
#     plt.plot(thread_nums, dimm_single_avg_cvs, 'g-^', label='DIMM - SameCh Amp', linewidth=2, markersize=6)
#     plt.plot(thread_nums, dimm_dual_avg_cvs, 'm-x', label='DIMM - MultiCh Amp', linewidth=2, markersize=6)

#     plt.xlabel('Thread Number', fontsize=12)
#     plt.ylabel('Coefficient of Variation (CV)', fontsize=12)
#     # plt.title('Coefficient of Variation vs Thread Number\n(CXL Single vs Dual Channel - baidu.com)', fontsize=14)
#     plt.grid(True, alpha=0.3)
#     plt.legend(fontsize=12)
    
#     # Set x-axis to show all thread numbers
#     plt.xticks(thread_nums)
    
#     # Format y-axis to show more decimal places
#     plt.gca().yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'{x:.4f}'))
#     plt.ylim(0.00, 0.09)
#     plt.yticks(np.linspace(0.00, 0.09, 10))
    
#     plt.tight_layout()
#     plt.savefig('cv_comparison.pdf', bbox_inches='tight')
    
#     print(f"\nPlot saved as 'cv_comparison.pdf'")

def plot_cv_comparison(results_cxl_single, results_dimm_dual):
    """Plot CV comparison for CXL SC Amp and DIMM MC Amp."""
    thread_nums = list(range(13))
    cxl_single_avg = []
    dimm_dual_avg = []

    for thread_num in thread_nums:
        if thread_num in results_cxl_single:
            cxl_single_avg.append(results_cxl_single[thread_num]['avg_cv'])
        else:
            cxl_single_avg.append(np.nan)
        
        if thread_num in results_dimm_dual:
            dimm_dual_avg.append(results_dimm_dual[thread_num]['avg_cv'])
        else:
            dimm_dual_avg.append(np.nan)

    fig, ax = plt.subplots(figsize=(5, 2))
    ax.plot(thread_nums, cxl_single_avg, marker='o', color='#3B6DAA', label='ASIC-CXL-1', linewidth=2, markersize=4)
    ax.plot(thread_nums, dimm_dual_avg, marker='x', color='#B2182B', label='DIMM', linewidth=1.5, markersize=4)

    ax.set_xlabel('Mem Amplifier Thread Number', fontsize=12)
    ax.set_ylabel('Coefficient of Variation', fontsize=12)
    ax.yaxis.set_label_coords(-0.17, 0.45)
    ax.set_axisbelow(True)
    ax.grid(True, axis='y', which='major', alpha=0.25)
    ax.legend(fontsize=8, loc='upper center', ncol=2, frameon=True)
    
    ax.set_xlim(-1, 13)
    ax.set_xticks(np.arange(0, 13, 2))
    ax.set_ylim(-0.002, 0.04)
    ax.set_yticks([0.00, 0.01, 0.02, 0.03, 0.04])
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, p: f'{x:.2f}'))

    fig.savefig('cv_comparison.pdf', bbox_inches='tight')
    
    print(f"\nPlot saved as 'cv_comparison.pdf'")

def main():
    print("Starting CV analysis for CXL SC Amp and DIMM MC Amp...")
    print("=" * 60)
    
    print("\nAnalyzing CXL single channel data...")
    results_cxl_single = analyze_for_threads("cxl","single")

    print("\nAnalyzing DIMM dual channel data...")
    results_dimm_dual = analyze_for_threads("dimm","dual")

    plot_cv_comparison(results_cxl_single, results_dimm_dual)

if __name__ == "__main__":
    main()
