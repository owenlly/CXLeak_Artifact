# CXLeak

This artifact accompanies [CXLeak: Characterizing and Exploiting Contention in Compute Express Link (CXL) Memory](paper/CXLeak.pdf).
It includes benchmarks, archived measurements, and trained models for reproducing the paper's figures and tables.

## Repository structure

- [paper/](paper/) contains the paper PDF.
- [experiments/](experiments/) contains the benchmarks, data, plotting scripts and a README for each experiment.

## Artifact access

We provide reviewers with remote access to selected CXL memory devices during artifact evaluation. Connection instructions are included in the AE submission PDF, and access is limited to the review period.

Pool-CXL is a prototype owned by a third-party company, so we cannot provide access to it. SPEC CPU2017, including its workloads and executables, is not distributed with this artifact. Archived measurements are provided for these experiments.

## Prerequisites

| Component | Configuration |
|---|---|
| CPU | 2 × Intel Xeon Gold 6530, 32 cores per socket |
| Memory | DIMM, 2 × ASIC-CXL-1, 1 × ASIC-CXL-2 |
| OS | Ubuntu 24.04 LTS |
| System tools | GCC, make, libnuma development headers, msr-tools |
| Python | Python 3, NumPy, Matplotlib |

## Getting started

Start at the repository root, choose an experiment below, and follow its README from **Setup**. Each README lists additional dependencies, commands, expected runtimes, and outputs. Run one hardware measurement at a time on an otherwise idle server. Hardware experiments that change system settings require `sudo`; their READMEs explain configuration and restoration.

## Experiments

### Characterization

- [Fig. 3(a–c) — Bandwidth and latency](experiments/fig3_bandwidth-latency/)
- [Fig. 4(a,b) — Access types](experiments/fig4_access-types/) · [Fig. 4(c,d) — Prefetching](experiments/fig4_prefetching/)
- [Fig. 5(a,b) — Cross-SNC latency](experiments/fig5_cross-snc/latency/) · [Cache capacity](experiments/fig5_cross-snc/cache/)
- [Fig. 6 — Cross-machine Pool-CXL interference](experiments/cross-machine-cxl-pool/)
- [Fig. 7 — Requests in flight](experiments/fig7_requests-in-flight/)
- [Fig. 8 — CXL.io traffic and latency](experiments/fig8_cxl-io/)
- [Fig. 9 — Channel interference](experiments/fig9_channel-interference/)
- [CPU-side cross-device interference](experiments/cpu-side-cross-device/) · [Remote-socket NUMA effects](experiments/remote-socket-numa-effects/)
- Back-end DRAM — [Address mapping](experiments/backend-dram/address-mapping/) · [Channel placement](experiments/backend-dram/channel-mapping/) · [Row-hit position](experiments/backend-dram/row-hit-position/) · [Ramulator](experiments/backend-dram/ramulator/)

### Attacks

- Memory DoS — [Fig. 11, SPEC contention](experiments/fig11_spec-contention/) · [Fig. 12, SPEC with SNC2 off/on](experiments/fig12_spec-snc/) · [Fig. 13, LLM slowdown on Pool-CXL](experiments/fig13_llm-pool/)
- Covert channel — [Fig. 14, bandwidth and error rate](experiments/fig14_covert-channel/) · [Table IV, channel results](experiments/table4_covert-channel/)
- Application fingerprinting — [Fig. 15, burst response and latency variation](experiments/fig15_burst-fluctuations/) · [Fig. 16, website traces](experiments/fig16_website-fingerprints/) · [Table V, website classification](experiments/table5_website-fingerprinting/)

### Mitigation

- [Fig. 18 — CXLGuard bandwidth and latency](experiments/fig18_cxlguard/)
- [Fig. 19 — CXLGuard with SPEC](experiments/fig19_cxlguard-spec/)
