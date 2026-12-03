# Table IV — Covert channels

This experiment sends a fixed random 2048-bit message through CXL memory
contention and measures bandwidth and decoding errors. The ASIC-CXL-1 and
ASIC-CXL-2 commands run cross-process and cross-VM tests on Titan. Original
logs are also included for both devices and the Pool-CXL cross-machine case.

## Setup

For live measurements, use Titan with SNC2 off. ASIC-CXL-1 is on NUMA node 2
(socket 0); ASIC-CXL-2 is on NUMA node 4 (socket 1). The runner selects the
device's local CPU cores. Omitting `--device` defaults to ASIC-CXL-1.
GCC, libnuma development files, numactl, msr-tools, Python 3 and Matplotlib
are required. The cross-VM
test also needs QEMU/KVM, cloud-localds and OpenSSH; the Ubuntu 22.04 base
image is already prepared in `.cache/` on Titan and verified against
`vm-image.json` before use.

Regenerating archived results only requires Python 3 and Matplotlib.

From the artifact root:

```sh
cd experiments/table4_covert-channel
```

Run one experiment at a time. The runner selects performance mode, disables
SMT, prefetchers and automatic NUMA balancing, and reserves 2 MiB hugepages
on the selected CXL device. It restores these settings after completion,
error, or Ctrl-C.

## Check

Check each scenario without changing settings (about 1–3 seconds each):

```sh
python3 run.py --device asic-cxl-1 --scope cross-process --check
python3 run.py --device asic-cxl-1 --scope cross-vm --check
python3 run.py --device asic-cxl-2 --scope cross-process --check
python3 run.py --device asic-cxl-2 --scope cross-vm --check
```

## Run

Run ASIC-CXL-1 scenarios separately:

```sh
sudo python3 run.py --device asic-cxl-1 --scope cross-process
sudo python3 run.py --device asic-cxl-1 --scope cross-vm
```

Allow about 1–3 minutes for cross-process and 3–6 minutes for cross-VM,
including VM startup. Each command collects 10 successfully decoded trials,
retains every attempt, and stops after at most 60 attempts if decoding fails.
Retries can increase the running time.

Run ASIC-CXL-2 scenarios separately:

```sh
sudo python3 run.py --device asic-cxl-2 --scope cross-process
sudo python3 run.py --device asic-cxl-2 --scope cross-vm
```

Allow about 4–10 minutes for cross-process and 4–8 minutes for cross-VM,
including VM startup.

These commands use the original 15-thread, 1,024-address sender and two scans
for a 1 bit. For Titan, the cross-VM sender calibrates the idle interval using
measured scan and sleep times, and the receiver requests a 5 µs sampling sleep
instead of the original 50 ns. The original decoder and latency threshold are
unchanged. Each scope collects 10 decoded trials, retaining every attempt,
with a limit of 120 attempts; retries can increase the running time.
The cross-process test reserves 8 GiB of hugepages; cross-VM reserves 40 GiB.

| ASIC-CXL-1 configuration | Cross-process | Cross-VM |
|---|---|---|
| Sender threads | 10 | 15 |
| Sender addresses per scan | 256 | 128 |
| Address stride | 256 KiB | 256 KiB |
| Sender scan repetitions for 1 / 0 | 1 / 1 | 4 / 3 |
| Memory pages | 2 MiB | 2 MiB in guests and on the host |
| Host hugepage reservation | 5.5 GiB | 40 GiB (32 GiB sender VM + 8 GiB receiver VM) |

| Device | Cross-process placement | Cross-VM host CPU sets | Memory for both sides |
|---|---|---|---|
| ASIC-CXL-1 | Sender CPUs 0–9; receiver CPU 30 | Sender 0–20; receiver 28–31 | Node 2, socket 0 |
| ASIC-CXL-2 | Sender CPUs 32–46; receiver CPU 51 | Sender 32–52; receiver 60–63 | Node 4, socket 1 |

All listed CPUs are on the target memory's local socket. The VM CPU ranges
are affinity sets for QEMU; they are not a fixed vCPU-to-core mapping. The
comparison changes process isolation to two separate VMs while retaining
local access to the same CXL device. Each trial sends the fixed 2048-bit
message; trial duration depends on transmission and decoding, rather than a
fixed seconds-per-point sweep.

The ASIC-CXL-1 cross-process configuration uses the paper's 10 threads and
256 addresses.
Both sides finish initialization before transmission begins. The cross-VM
test creates temporary guests from the prepared base image and removes them
after the test; no existing author VM or login credentials are needed.

Each command prints a new directory under `results/`, containing:

- `table4-asic-cxl-1.csv` or `table4-asic-cxl-2.csv`, with its `.pdf` and `.png`;
- per-attempt receiver traces, sender logs and decoded results;
- trial summaries, configuration and machine-state records.

The table reports mean bandwidth and error rate over the 10 decoded trials,
using the original decoder's preamble, tail and parameter selection.

To run both scenarios sequentially (about 4–9 minutes):

```sh
sudo python3 run.py --device asic-cxl-1 --scope all
```

For ASIC-CXL-2, run both scenarios sequentially (about 8–18 minutes):

```sh
sudo python3 run.py --device asic-cxl-2 --scope all
```

## Expected results

A completed run provides 10 decoded trials for each selected scenario. Compare
mean bandwidth and bit error rate with the matching device/scenario in Table IV
and `reference_plots/`; `reference_data/` contains the archived trials. Live
measurements naturally vary between runs and need not equal the archived values.
Inspect trial summaries for the successful-trial count and total attempts.

## Plot saved measurements

Regenerate the table from the latest completed run for either scenario
(about 1–3 seconds each; no sudo):

```sh
python3 plot.py --device asic-cxl-1 --scope cross-process
python3 plot.py --device asic-cxl-1 --scope cross-vm
python3 plot.py --device asic-cxl-2 --scope cross-process
python3 plot.py --device asic-cxl-2 --scope cross-vm
```

After running both scenarios, combine their latest completed measurements:

```sh
python3 plot.py --device asic-cxl-1 --scope all
python3 plot.py --device asic-cxl-2 --scope all
```

### Reference data

Archived inputs are grouped by device and scenario:

```text
reference_data/
├── asic-cxl-1/
│   ├── summary.csv
│   ├── cross-process/
│   └── cross-vm/
├── asic-cxl-2/
│   ├── summary.csv
│   ├── cross-process/
│   └── cross-vm/
└── pool-cxl/
    ├── summary.csv
    └── cross-machine/
```

Each scenario contains its original `results.log` and collection/analysis
scripts. Pool-CXL also includes `cross-machine/trials.csv`. Each device's
`summary.csv` contains its archived table rows; the commands below recalculate
them from the logs.

Regenerate the ASIC-CXL-2 rows from its original logs (about 1–3 seconds):

```sh
python3 plot.py --device asic-cxl-2 --scope all --results reference_data
```

This reproduces 7.93 kbps / 4.85% error for cross-process and
6.96 kbps / 11.87% error for cross-VM. The original logs are in
`reference_data/asic-cxl-2/`, and the reference table is
`reference_plots/table4-asic-cxl-2.pdf`.

Regenerate the Pool-CXL cross-machine row from its original log
(about 1–3 seconds; no sudo or CXL hardware):

```sh
python3 plot.py --scope cross-machine --results reference_data
```

The Pool-CXL device is a prototype owned by a third-party company, so we cannot
provide reviewers with access to it. This command averages the five decoded
trials; all 21 attempts are retained in
`reference_data/pool-cxl/cross-machine/results.log`.
It generates `table4-pool-cxl.csv`, `.pdf` and `.png`, plus
`cross-machine-trials.csv`. The averages reproduce 4.49 kbps bandwidth and
8.12% error rate in Table IV(b).

To regenerate the ASIC-CXL-1 and Pool-CXL archived rows (about 1–3 seconds):

```sh
python3 plot.py --device asic-cxl-1 --scope all --results reference_data
```

The combined archived table is saved as `table4-covert-channel.csv`, `.pdf`
and `.png`.

Each plot command writes a new timestamped directory under `plots/`.
The original trial logs are in `reference_data/`. `reference_plots/` retains
one PDF for each device: ASIC-CXL-1, ASIC-CXL-2, and Pool-CXL.

## Restore after a hard interruption

Normal completion and Ctrl-C restore settings automatically. After a killed
runner, restore its saved state (usually under 1 minute):

```sh
sudo python3 run.py --restore latest
```

This stops the run's remaining processes, removes temporary VM disks and
keys, releases its hugepages, and restores the saved machine settings.
