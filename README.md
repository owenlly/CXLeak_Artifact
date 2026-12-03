# CXLeak

This artifact accompanies [CXLeak: Characterizing and Exploiting Contention in Compute Express Link (CXL) Memory](paper/CXLeak.pdf).
It includes benchmarks, archived measurements, and trained models for reproducing the paper's figures and tables.

## Repository structure

- [paper/](paper/) contains the paper PDF.
- [experiments/](experiments/) contains the benchmarks, data, plotting scripts and a README for each experiment.

## Artifact access

We provide reviewers with remote access to selected CXL memory devices during artifact evaluation. Connection instructions are in the AE PDF submitted through HotCRP, not the paper PDF in this repository. Access is limited to the review period.

Pool-CXL is a prototype owned by a third-party company, so we cannot provide access to it. SPEC CPU2017, including its workloads and executables, is not distributed with this artifact. Archived measurements are provided for these experiments.

## Evaluation platform

This is the AE server's configuration. It is already set up; reviewers do not need to install anything.

| Component | Configuration |
|---|---|
| CPU | 2 × Intel Xeon Gold 6530, 32 cores per socket |
| Memory | DIMM, 2 × ASIC-CXL-1, 1 × ASIC-CXL-2 |
| OS | Ubuntu 24.04 LTS with a locally built Linux 6.12.19 kernel (`uname -r`: `6.12.19cxleak`) |
| System tools | GCC, make, libnuma development headers, msr-tools |
| Python | Python 3, NumPy, Matplotlib |

The READMEs refer to NUMA nodes and CPUs by number. With SNC2 off, the layout is:

| NUMA node | Memory | Attached to | Local CPUs |
|---|---|---|---|
| 0 | DIMM, 64 GB | Socket 0 | 0–31 |
| 1 | DIMM, 64 GB | Socket 1 | 32–63 |
| 2 | First ASIC-CXL-1, 256 GB | Socket 0 | 0–31 |
| 3 | Second ASIC-CXL-1, 256 GB | Socket 0 | 0–31 |
| 4 | ASIC-CXL-2, 256 GB | Socket 1 | 32–63 |

"Local" means a CPU on the socket the memory is attached to; "remote" means a CPU on the other socket. CPUs 64–127 are the hyperthread siblings, which the runners take offline while measuring.

## Getting started

**On the AE server**, the artifact is already checked out for the reviewer account. System tools, Python packages and the Table IV VM image are preinstalled; nothing needs to be cloned or built.

**Elsewhere**, clone with the Ramulator submodule (about 1.4 GB download) and install the two Python packages used for plotting:

```sh
git clone --recurse-submodules https://github.com/owenlly/CXLeak_Artifact.git
cd CXLeak_Artifact
sudo apt install python3-numpy python3-matplotlib
```

NumPy and Matplotlib are also what the experiments' `requirements.txt` files list, for use with pip in a virtual environment. Table V creates its own pinned environment. A fresh clone can redraw every figure from archived data; live measurements need the hardware above, and Table IV's cross-VM test needs a VM image that its README explains how to download.

### Quick check

About one minute, no sudo, and no change to machine settings:

```sh
python3 experiments/quick_check.py
```

This runs every experiment's `--check` and redraws every figure and table from archived data, printing one line per command. On the AE server with SNC2 off, the three checks that need SNC2 are reported as `SNC2`, and Table V's checks as `ENV` until its Python environment has been created; everything else should be `OK`. Away from the AE server, add `--plots-only` to skip the hardware checks.

Then choose an experiment below and follow its README. Each README lists additional dependencies, commands, expected runtimes, expected results, and outputs.

## Common workflow

Every experiment directory uses the same commands and layout:

| Item | Purpose |
|---|---|
| `python3 run.py --check` | Verifies the hardware layout and required tools. No sudo; changes nothing. Continue only if it passes. |
| `sudo python3 run.py …` | Builds the bundled `benchmark/` sources, measures, and writes logs, CSV summaries, machine-state records and the figure to a new `results/<run>-<timestamp>/`. |
| `python3 plot.py …` | Redraws the latest completed matching run in `results/` into a new `plots/<run>-<timestamp>/`. No sudo. |
| `python3 plot.py … --results reference_data` | Redraws the authors' archived measurements instead. Needs no hardware. |
| `reference_data/`, `reference_plots/` | The archived measurements and the figures drawn from them, for comparison. |

Nothing is overwritten: each run and each redraw gets its own directory, named after what was run and when it started. For example, `sudo python3 run.py --device dimm` writes to `results/dimm-20261203-221847-652990/`, and `python3 plot.py --device dimm --results reference_data` writes to `plots/dimm-reference_data-20261203-222105-104233/`. In each plot directory, `plot-inputs.json` records the data the redraw used.

**Comparing results.** Each README has an *Expected results* section that states the trend supporting the paper's claim. Live latency and bandwidth values vary between runs, so compare trends and relative differences with `reference_plots/` rather than exact values. Figures are PDFs; copy them to your own machine (for example with `scp`) to view them.

**System settings.** Hardware runners need `sudo` because, while measuring, they select the performance governor and turn off SMT and the hardware prefetchers; several also turn off automatic NUMA balancing. Table IV reserves 2 MiB hugepages, and Fig. 18 uses resctrl and a temporary cgroup. The previous state is saved in `results/<run>-<timestamp>/system-state-before.json` and restored when the run completes, fails, or is stopped with Ctrl-C.

**One run at a time.** Run measurements one after another on an otherwise idle server. The sudo runners share a lock, so a second run started while another is active exits immediately with `BlockingIOError` instead of disturbing it. Use `tmux` or `screen` for long runs: a dropped SSH session can kill the runner before it restores settings.

**After a hard interruption.** If a runner dies without Ctrl-C (`kill -9`, a dropped SSH session), benchmark processes can keep running and settings stay changed. In the interrupted experiment's directory:

```sh
pgrep -af '/tmp[^ ]*/benchmark/'       # List leftover benchmark processes
sudo pkill -f '/tmp[^ ]*/benchmark/'   # Stop them
sudo python3 run.py --restore latest   # Restore the saved settings
```

`--restore latest` uses the state saved by that experiment's most recently started run.

**Archived data.** Paths recorded in archived logs are relative to the artifact root. Paths that begin with `cxl_contention_security/` refer to the authors' original working repository, which is not part of this artifact.

## SNC2 experiments

Fig. 5 (cross-SNC latency and the SNC2 half of the cache-capacity test) and Fig. 9(a) need Sub-NUMA Clustering, which splits each socket into two NUMA nodes (CPUs 0–15 and 16–31 on socket 0). On this server, that requires physically removing ASIC-CXL-1, enabling SNC2 in the BIOS and rebooting, which cannot be done remotely.

- To run them live, contact the authors through HotCRP to schedule the reconfiguration.
- Otherwise, redraw them from the archived data with the commands in their READMEs.

All other experiments use the default SNC2-off configuration.

## Experiments

Times include all devices and modes unless noted. Entries without a figure number are labelled with the paper section or table they support.

**Total: 7–8 hours with SNC2 off.** SNC2 live tests add 20–25 min, excluding hardware changes and reboots.

### Characterization

| Experiment | Estimated time |
|---|---|
| [Fig. 3(a–c) — Bandwidth and latency](experiments/fig3_bandwidth-latency/) | 38–40 min |
| [Fig. 4(a,b) — Access types](experiments/fig4_access-types/) | 26–28 min |
| [Fig. 4(c,d) — Prefetching](experiments/fig4_prefetching/) | 50 min |
| [Fig. 5(a,b) — Cross-SNC latency](experiments/fig5_cross-snc/latency/) | 12–14 min live (SNC2); <5 s archived |
| [Sec. III-B — Cache capacity under SNC2](experiments/fig5_cross-snc/cache/) | 2 min per SNC configuration |
| [Fig. 6 — Cross-machine Pool-CXL interference](experiments/fig6_cross-machine-cxl-pool/) | <5 s |
| [Fig. 7 — Requests in flight](experiments/fig7_requests-in-flight/) | 38–40 min |
| [Fig. 8 — CXL.io traffic and latency](experiments/fig8_cxl-io/) | 15–16 min |
| [Fig. 9 — Channel interference](experiments/fig9_channel-interference/) | 7–8 min per panel |
| [Sec. III-B — CPU-side cross-device interference](experiments/cpu-side-cross-device/) | 8–10 min |
| [Sec. III-B — Remote-socket NUMA effects](experiments/remote-socket-numa-effects/) | 38–41 min |
| [Table III — Back-end DRAM address mapping](experiments/backend-dram/address-mapping/) | 3–6 min |
| [Table III — Back-end DRAM channel placement](experiments/backend-dram/channel-mapping/) | 16–18 min |
| [Sec. III-C — Back-end DRAM row-hit position](experiments/backend-dram/row-hit-position/) | 2–4 min |
| [Sec. III-C — Back-end DRAM mapping in Ramulator](experiments/backend-dram/ramulator/) | 3–6 min, including first build |

### Attacks

| Experiment | Estimated time |
|---|---|
| [Fig. 11 — SPEC contention](experiments/fig11_spec-contention/) | 1–3 s |
| [Fig. 12 — SPEC with SNC2 off/on](experiments/fig12_spec-snc/) | 1–3 s |
| [Fig. 13 — LLM slowdown on Pool-CXL](experiments/fig13_llm-pool/) | 1–3 s |
| [Fig. 14 — Covert-channel bandwidth and error rate](experiments/fig14_covert-channel/) | 1–3 s |
| [Table IV — Covert-channel results](experiments/table4_covert-channel/) | 15–30 min |
| [Fig. 15 — Burst response and latency variation](experiments/fig15_burst-fluctuations/) | (a) 1–2 min; (b) 5–10 s |
| [Fig. 16 — Website traces](experiments/fig16_website-fingerprints/) | 2–3 min |
| [Table V — Website classification](experiments/table5_website-fingerprinting/) | 10–15 min |

### Mitigation

| Experiment | Estimated time |
|---|---|
| [Fig. 18 — CXLGuard bandwidth and latency](experiments/fig18_cxlguard/) | 2–2.25 h |
| [Fig. 19 — CXLGuard with SPEC](experiments/fig19_cxlguard-spec/) | 1–3 s |
