# Figure 5 — Cross-SNC experiments

These experiments test how SNC2 affects memory interference and usable cache
capacity for DIMM and ASIC-CXL-2. The latency test measures interference between
SNC domains; the cache test locates the usable LLC boundary with pointer chasing.

## Setup

SNC2 requires a BIOS change and reboot. On this server ASIC-CXL-1 must be removed
before SNC2 can take effect; keep ASIC-CXL-2 installed. The author arranges the
hardware change before remote review. Each part's README provides the topology
check, measurement commands, plotting commands, and outputs.

## Experiments

| Part | Configuration and time | Instructions |
|---|---|---|
| Cross-SNC latency, Figure 5(a,b) | SNC2 on; DIMM and ASIC-CXL-2, about 6 minutes each | [latency/](latency/) |
| Cache capacity | SNC2 off baseline, then SNC2 on; both devices, about 2 minutes per configuration | [cache/](cache/) |

Both parts include `reference_data/` and `reference_plots/`. Their READMEs also
provide commands to redraw those measurements in seconds when the required
BIOS/hardware configuration cannot be arranged.
