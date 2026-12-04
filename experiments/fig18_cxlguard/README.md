# Figure 18 — CXLGuard bandwidth and latency

Compares bandwidth limiting, bandwidth plus CPU capping, and page migration
under increasing memory traffic. Migration moves pages between two ASIC-CXL-1 devices.

Use SNC2 off, both ASIC-CXL-1 devices, `pqos`, `migratepages`, resctrl and cgroup v2
CPU control. These are prepared on the AE server.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig18_cxlguard
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --scope mba-only        # 40–45 min
sudo python3 run.py --scope mba-cpu-cap     # 40–45 min
sudo python3 run.py --scope page-migration  # 40–45 min
```

Total: about 2–2.25 hours. Run policies sequentially.

If the check or a run reports that resctrl is still mounted in another service's mount
namespace, run the `systemctl restart` command it prints, then start the run again. This
happens when a system service restarts while a run has resctrl mounted.

## Plot

Latest completed measurements (a few seconds; no sudo):

```sh
python3 plot.py --scope all  # After all three policies finish
```

For one policy, replace `all` with `mba-only`, `mba-cpu-cap` or `page-migration`.

Archived reference data (a few seconds):

```sh
python3 plot.py --scope all --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

Compare the policies at the same bandwidth-worker count. In the reference runs, adding the
CPU cap bounds latency more tightly than MBA alone at some cost in bandwidth, and page
migration moves traffic to the second ASIC-CXL-1. Compare `fig18-points.csv`, each
policy's `summary.csv` and the curves with `reference_data/` and `reference_plots/`. The
controller's trigger points are measured live and may shift between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), this command stops the run's remaining processes and restores the
saved machine and resource-control settings:

```sh
sudo python3 run.py --restore latest
```
