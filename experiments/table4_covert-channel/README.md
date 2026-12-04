# Table IV — Covert channels

Measures bandwidth and error rate for cross-process and cross-VM covert channels
on ASIC-CXL-1/2. The Pool-CXL cross-machine results and the FPGA-CXL results use
archived data because those devices cannot be provided for reviewer access.

Use the prepared AE environment with SNC2 off. On the AE server, the VM base image and
all dependencies are already installed; a fresh clone needs the extra step below.

## Run

From the artifact root; run each scenario separately (about 15–30 min total):

```sh
cd experiments/table4_covert-channel
sudo modprobe msr
python3 run.py --device asic-cxl-1 --scope cross-process --check
python3 run.py --device asic-cxl-1 --scope cross-vm --check
python3 run.py --device asic-cxl-2 --scope cross-process --check
python3 run.py --device asic-cxl-2 --scope cross-vm --check

sudo python3 run.py --device asic-cxl-1 --scope cross-process  # 1–3 min
sudo python3 run.py --device asic-cxl-1 --scope cross-vm       # 3–6 min
sudo python3 run.py --device asic-cxl-2 --scope cross-process  # 4–10 min
sudo python3 run.py --device asic-cxl-2 --scope cross-vm       # 4–8 min
```

Each scenario collects 10 decoded trials; retries can extend the runtime.

### Fresh clone only

The cross-VM scenarios boot an Ubuntu 22.04 cloud image (692 MB) that is not stored in
the repository. The AE server already has it. Elsewhere, download it into this directory
before the cross-VM check; `run.py` verifies it against the checksum in `vm-image.json`:

```sh
mkdir -p .cache
wget -O .cache/ubuntu-22.04-base.qcow2 https://cloud-images.ubuntu.com/releases/jammy/release-20251216/ubuntu-22.04-server-cloudimg-amd64.img
```

The cross-VM scenarios also need QEMU/KVM, `cloud-localds` and OpenSSH.

## Plot

After both scenarios finish for a device, redraw its latest results (1–3 s):

```sh
python3 plot.py --device asic-cxl-1 --scope all
python3 plot.py --device asic-cxl-2 --scope all
```

For a single scenario, replace `all` with `cross-process` or `cross-vm`.
Redraw archived data (1–3 s per command):

```sh
python3 plot.py --device asic-cxl-1 --scope all --results reference_data
python3 plot.py --device asic-cxl-2 --scope all --results reference_data
python3 plot.py --device fpga-cxl --scope all --results reference_data
python3 plot.py --scope cross-machine --results reference_data
```

Measurements and table PDFs/CSVs: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

A completed run gives 10 decoded trials per scenario. Compare the mean bandwidth and bit
error rate with Table IV, shown below; live values vary between runs and need not equal
it.

| Device | Scenario | Bandwidth | Error rate |
|---|---|---:|---:|
| ASIC-CXL-1 | Cross-process | 7.32 kbps | 5.89% |
| ASIC-CXL-1 | Cross-VM | 4.76 kbps | 3.74% |
| ASIC-CXL-2 | Cross-process | 7.93 kbps | 4.85% |
| ASIC-CXL-2 | Cross-VM | 6.96 kbps | 11.87% |
| FPGA-CXL | Cross-process (archived only) | 5.81 kbps | 4.73% |
| FPGA-CXL | Cross-VM (archived only) | 5.88 kbps | 6.80% |
| Pool-CXL | Cross-machine (archived only) | 4.49 kbps | 8.12% |

Redrawing the archived data reproduces these values, except that the redraw rounds three
bandwidths up where the paper truncates: ASIC-CXL-1 cross-VM is 4.77 kbps, and FPGA-CXL
is 5.82 kbps (cross-process) and 5.89 kbps (cross-VM). The trial summaries in each results directory list the
successful-trial count and total attempts; compare the tables with `reference_plots/`.

## After a hard interruption

Settings and temporary VMs are cleaned up on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), this command stops the run's remaining processes, removes its temporary VM
disks, releases its hugepages and restores the saved settings:

```sh
sudo python3 run.py --restore latest
```
