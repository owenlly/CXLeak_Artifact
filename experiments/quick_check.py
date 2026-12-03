#!/usr/bin/env python3
"""Smoke test: run every experiment's --check and redraw every figure from archived data.

No sudo is needed and no machine setting is changed. The commands are the ones
documented in the experiment READMEs; measurements (the sudo commands) are never run.
"""
import argparse
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

EXPERIMENTS = Path(__file__).resolve().parent
# Directories whose READMEs do not describe reviewer commands.
SKIPPED = {".venv", "results", "plots", "benchmark", "reference_data", "tests"}


def natural(path):
    """Sort fig3 before fig11."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(path))]


def experiment_readmes():
    """Yield the README of every experiment directory, in figure order."""
    for readme in sorted(EXPERIMENTS.glob("**/README.md"), key=natural):
        if SKIPPED & set(readme.relative_to(EXPERIMENTS).parts):
            continue
        if (readme.parent / "plot.py").is_file():
            yield readme


def documented_commands(readme):
    """Yield the argument list of each python3 command in the README's sh blocks."""
    for block in re.findall(r"```sh\n(.*?)```", readme.read_text(), re.S):
        for line in block.splitlines():
            argv = shlex.split(line, comments=True)
            if argv[:1] == ["sudo"]:
                argv = argv[1:]
            if argv[:1] == ["python3"] and argv[1:2] in (["run.py"], ["plot.py"]):
                yield line.split("#")[0].strip().startswith("sudo"), argv[1:]


def safe_commands(readme, checks, plots):
    """Select the hardware checks and the archived-data redraws; skip every sudo command."""
    live = (readme.parent / "run.py").is_file()
    for needs_sudo, argv in documented_commands(readme):
        if needs_sudo:
            continue
        if "--check" in argv:
            if checks:
                yield "check", argv
        elif argv[0] == "plot.py" and ("--results" in argv or not live):
            if plots:
                yield "plot", argv


def run(readme, kind, argv):
    directory = readme.parent
    own_python = directory / ".venv/bin/python3"
    wants_environment = "python3 -m venv" in readme.read_text()
    if kind == "check" and wants_environment and not own_python.is_file():
        return "ENV", 0.0, "create this experiment's Python environment first (see its README)"
    python = str(own_python) if own_python.is_file() else sys.executable
    started = time.monotonic()
    try:
        result = subprocess.run([python, *argv], cwd=directory, capture_output=True,
                                text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return "FAIL", time.monotonic() - started, "timed out after 600 s"
    elapsed = time.monotonic() - started
    if result.returncode == 0:
        return "OK", elapsed, ""
    lines = (result.stderr.strip() or result.stdout.strip()).splitlines()
    message = lines[-1].strip() if lines else f"exit status {result.returncode}"
    # A check for the other BIOS configuration is expected to be refused.
    if kind == "check" and "SNC2" in message:
        return "SNC2", elapsed, message
    return "FAIL", elapsed, message


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--plots-only", action="store_true",
                       help="Only redraw archived data (for machines without the CXL hardware)")
    group.add_argument("--checks-only", action="store_true", help="Only run the hardware checks")
    args = parser.parse_args()
    counts = {"OK": 0, "SNC2": 0, "ENV": 0, "FAIL": 0}
    for readme in experiment_readmes():
        name = readme.parent.relative_to(EXPERIMENTS)
        for kind, argv in safe_commands(readme, not args.plots_only, not args.checks_only):
            status, elapsed, message = run(readme, kind, argv)
            counts[status] += 1
            print(f"[{status:^4}] {name}: python3 {' '.join(argv)}  ({elapsed:.1f} s)", flush=True)
            if message:
                print(f"       {message}", flush=True)
    print(f"\n{counts['OK']} passed, {counts['SNC2']} need the other SNC2 configuration, "
          f"{counts['ENV']} skipped without their Python environment, {counts['FAIL']} failed.")
    if not args.checks_only:
        print("Redrawn figures are in each experiment's plots/<run>-<timestamp>/; "
              "compare them with reference_plots/.")
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
