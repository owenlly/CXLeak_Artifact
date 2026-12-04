# CXLeak

Artifact for the paper [CXLeak: Characterizing and Exploiting Contention in Compute Express Link (CXL) Memory](paper/CXLeak.pdf).
It contains the benchmarks, the authors' archived measurements, and the scripts that reproduce the paper's figures and tables.

## Requirements

Live measurements need CXL memory devices, so reviewers get remote access to the authors' server during the review period. Login details are in the AE PDF on HotCRP. The server is ready to use: the artifact is checked out in `~/CXLeak_Artifact`, and nothing needs to be installed or built.

| Component | AE server |
|---|---|
| CPU | 2 × Intel Xeon Gold 6530, 32 cores per socket |
| Memory | DIMM, 2 × ASIC-CXL-1, 1 × ASIC-CXL-2 |
| OS | Ubuntu 24.04 LTS, Linux 6.12.19 |
| Software | GCC, make, libnuma development headers, msr-tools, Python 3, NumPy, Matplotlib |

Some parts of the paper's setup cannot be provided for live testing. Pool-CXL is a third-party prototype that we cannot give access to, FPGA-CXL cannot be provided because of IP licensing restrictions, and SPEC CPU2017 cannot be redistributed. Their results are redrawn from archived measurements.

On any other machine, every figure can still be redrawn from the archived measurements. That needs only Python 3, NumPy and Matplotlib:

```sh
git clone --recurse-submodules https://github.com/owenlly/CXLeak_Artifact.git   # About 1.4 GB
cd CXLeak_Artifact
sudo apt install python3-numpy python3-matplotlib
```

## Quick check

About one minute. No sudo, and nothing on the machine is changed:

```sh
python3 experiments/quick_check.py
```

It runs every experiment's hardware check and redraws every figure from archived data, printing one line per command. On the AE server, every line should be `OK` except three `SNC2` lines (experiments that need a BIOS setting, see below) and Table V's `ENV` lines (until its Python environment is created). On another machine, add `--plots-only`.

## Running an experiment

Each experiment has its own directory under [experiments/](experiments/), with a README that gives its commands, runtime and expected results. All of them follow the same pattern, shown here for Fig. 3:

```sh
cd experiments/fig3_bandwidth-latency
sudo modprobe msr
python3 run.py --check                                  # Is the hardware as expected? No sudo
sudo python3 run.py --device dimm                       # Measure; writes results/<run>-<timestamp>/
python3 plot.py --device dimm                           # Draw that run; writes plots/<run>-<timestamp>/
python3 plot.py --device all --results reference_data   # Or draw the authors' archived data
```

Compare each figure with the one in the experiment's `reference_plots/` and with the *Expected results* section of its README. Live latency and bandwidth values vary between runs, so compare trends, not exact numbers.

For live runs:

- Run one experiment at a time, inside `tmux` or `screen`.
- The `sudo` runners change system settings while measuring and restore them when they finish or are stopped with Ctrl-C. If a runner is killed instead (for example, the SSH session drops), the settings stay changed. That experiment's README has a section named "After a hard interruption" with the two commands that restore them.

[experiments/README.md](experiments/README.md) has the details: the server's NUMA layout, the settings the runners change, and how output directories are named.

## Experiments

All live runs together take 7–8 hours. Entries that take only seconds redraw archived measurements; these include the Pool-CXL and SPEC CPU2017 experiments. The FPGA-CXL results (Fig. 3(d) and the FPGA-CXL rows of Tables IV and V) also come from archived data.

Fig. 5 and Fig. 9(a) need SNC2, a BIOS setting that cannot be changed remotely. To run them live (20–25 min more), contact the authors through HotCRP; otherwise redraw them from the archived data.

### Characterization

| Experiment | Estimated time |
|---|---|
| [Fig. 3 — Bandwidth and latency](experiments/fig3_bandwidth-latency/) | 38–40 min |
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
| [Table V — Website classification](experiments/table5_website-fingerprinting/) | 15–20 min |

### Mitigation

| Experiment | Estimated time |
|---|---|
| [Fig. 18 — CXLGuard bandwidth and latency](experiments/fig18_cxlguard/) | 2–2.25 h |
| [Fig. 19 — CXLGuard with SPEC](experiments/fig19_cxlguard-spec/) | 1–3 s |

## License

The code, archived measurements and trained models in this repository are released under the [MIT License](LICENSE). Ramulator 2, included as a submodule, carries its own MIT license. The paper in `paper/` is not covered by this license.
