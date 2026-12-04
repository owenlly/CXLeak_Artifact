# Notes for all experiments

Reference material for live runs. The [top-level README](../README.md) lists the experiments and their runtimes; each experiment's own README gives its commands and expected results.

## Server layout

The READMEs refer to NUMA nodes and CPUs by number. With SNC2 off, the layout is:

| NUMA node | Memory | Attached to | Local CPUs |
|---|---|---|---|
| 0 | DIMM, 64 GB | Socket 0 | 0–31 |
| 1 | DIMM, 64 GB | Socket 1 | 32–63 |
| 2 | First ASIC-CXL-1, 256 GB | Socket 0 | 0–31 |
| 3 | Second ASIC-CXL-1, 256 GB | Socket 0 | 0–31 |
| 4 | ASIC-CXL-2, 256 GB | Socket 1 | 32–63 |

"Local" means a CPU on the socket the memory is attached to; "remote" means a CPU on the other socket. CPUs 64–127 are the hyperthread siblings, which the runners take offline while measuring.

The kernel is a locally built Linux 6.12.19 (`uname -r`: `6.12.19cxleak`).

## Commands and directories

| Command | Purpose |
|---|---|
| `python3 run.py --check` | Verifies the hardware layout and required tools. No sudo; changes nothing. Continue only if it passes. |
| `sudo python3 run.py …` | Builds the `benchmark/` sources, measures, and writes logs, CSV summaries, machine-state records and the figure to a new `results/<run>-<timestamp>/`. |
| `python3 plot.py …` | Redraws the latest completed matching run in `results/` into a new `plots/<run>-<timestamp>/`. No sudo. |
| `python3 plot.py … --results reference_data` | Redraws the authors' archived measurements instead. Needs no hardware. |

`reference_data/` and `reference_plots/` hold the archived measurements and the figures drawn from them.

Nothing is overwritten: each run and each redraw gets its own directory, named after what was run and when it started. For example, `sudo python3 run.py --device dimm` writes to `results/dimm-20261203-221847-652990/`, and `python3 plot.py --device dimm --results reference_data` writes to `plots/dimm-reference_data-20261203-222105-104233/`. In each plot directory, `plot-inputs.json` records the data the redraw used.

Figures are PDFs; copy them to your own machine (for example with `scp`) to view them.

Away from the AE server, NumPy and Matplotlib can also be installed with pip in a virtual environment: the experiments' `requirements.txt` files list them. Table V creates its own pinned environment, and Table IV's cross-VM test needs a VM image; their READMEs explain both.

## System settings

Hardware runners need `sudo` because, while measuring, they select the performance governor and turn off SMT and the hardware prefetchers; several also turn off automatic NUMA balancing. Table IV reserves 2 MiB hugepages, and Fig. 18 uses resctrl and a temporary cgroup.

The previous state is saved in `results/<run>-<timestamp>/system-state-before.json` and restored when the run completes, fails, or is stopped with Ctrl-C.

## One run at a time

Run measurements one after another on an otherwise idle server. The sudo runners share a lock, so a second run started while another is active exits immediately with `BlockingIOError` instead of disturbing it.

Use `tmux` or `screen` for long runs: a dropped SSH session can kill the runner before it restores settings.

## After a hard interruption

If a runner dies without Ctrl-C (`kill -9`, a dropped SSH session), benchmark processes can keep running and settings stay changed. In the interrupted experiment's directory:

```sh
pgrep -af '/tmp[^ ]*/benchmark/'       # List leftover benchmark processes
sudo pkill -f '/tmp[^ ]*/benchmark/'   # Stop them
sudo python3 run.py --restore latest   # Restore the saved settings
```

`--restore latest` uses the state saved by that experiment's most recently started run.

## SNC2 experiments

Fig. 5 (cross-SNC latency and the SNC2 half of the cache-capacity test) and Fig. 9(a) need Sub-NUMA Clustering, which splits each socket into two NUMA nodes (CPUs 0–15 and 16–31 on socket 0). On this server, that requires physically removing ASIC-CXL-1, enabling SNC2 in the BIOS and rebooting, which cannot be done remotely.

- To run them live, contact the authors through HotCRP to schedule the reconfiguration.
- Otherwise, redraw them from the archived data with the commands in their READMEs.

All other experiments use the default SNC2-off configuration.

## Archived data

Paths recorded in archived logs are relative to the artifact root. Paths that begin with `cxl_contention_security/` refer to the authors' original working repository, which is not part of this artifact.

The FPGA-CXL and Pool-CXL data were measured on other servers (Systems C and D in Table I of the paper), so the core and NUMA node numbers in those logs differ from the AE server's.
