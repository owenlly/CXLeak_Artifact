"""Shared result selection for the reviewer commands."""
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import re


def case_directory(directory, case):
    """Locate a case in a live run or its categorized reference directory."""
    directory = Path(directory)
    nested = directory / case
    if nested.is_dir():
        return nested
    if directory.name == case and directory.is_dir():
        return directory
    raise FileNotFoundError(f"No {case} measurements in {directory}")


def _runs(root, completed):
    for directory in (Path(root) / "results").glob("*"):
        if not directory.is_dir():
            continue
        try:
            info = json.loads((directory / "environment.json").read_text())
            if info["hostname"] != platform.node():
                continue
            record = (json.loads((directory / "completed.json").read_text())
                      if completed else info)
            stamp = datetime.fromisoformat(record["completed_utc" if completed else "started_utc"])
            if stamp.tzinfo is None:
                continue
        except (OSError, KeyError, ValueError, TypeError):
            continue
        yield stamp, directory.resolve(), info


def _reference_runs(directory):
    """Read an explicitly selected, portable collection of completed runs."""
    directory = Path(directory).resolve()
    index = json.loads((directory / "index.json").read_text())
    if index.get("format") != "cxleak-reference-runs-v1":
        raise ValueError(f"Unsupported reference index: {directory}")
    for entry in index["runs"]:
        run = (directory / entry["path"]).resolve()
        if not run.is_relative_to(directory):
            raise ValueError("Reference run must be inside reference_data")
        info = json.loads((run / "environment.json").read_text())
        completed = json.loads((run / "completed.json").read_text())
        stamp = datetime.fromisoformat(completed["completed_utc"])
        if stamp.tzinfo is None:
            raise ValueError(f"Reference run has no timezone: {run}")
        # Figure 7(a) derives its device-level estimates from Figure 3 runs.
        info["scopes"] = list(set(info.get("scopes", [])) | set(entry.get("derived_scopes", [])))
        yield stamp, run, info


def select_results(root, explicit=None, *, devices=(), bw_mode=None, snc2=None, scope=None):
    reference = Path(explicit).resolve() if explicit is not None else None
    if reference is not None and not (reference / "index.json").is_file():
        result = reference
    else:
        matches = []
        candidates = (_reference_runs(reference) if reference is not None
                      else _runs(root, completed=True))
        for stamp, directory, info in candidates:
            if not set(devices).issubset(info.get("devices", [])):
                continue
            if bw_mode is not None and info.get("parameters", {}).get("BW_RW") != bw_mode:
                continue
            if snc2 is not None and info.get("snc2") is not snc2:
                continue
            if scope is not None and scope not in info.get("scopes", []):
                continue
            matches.append((stamp, directory))
        if not matches:
            selection = {"devices": list(devices), "bw_mode": bw_mode, "snc2": snc2, "scope": scope}
            location = reference if reference is not None else Path(root) / "results"
            raise RuntimeError(f"No completed matching run in {location}: {selection}. Run the measurement first.")
        result = max(matches)[1]
    print(f"Using results: {result}", flush=True)
    return result


def run_name(args=None):
    """Name a new results or plots directory after what was run, then the time.

    `--device dimm` gives `dimm-20261203-221847-652990`; a redraw of the archived data
    (`--results reference_data`) gives `dimm-reference_data-20261203-221847-652990`.
    """
    parts = [getattr(args, option, None) for option in ("device", "scope")]
    if getattr(args, "bw_mode", None):
        parts.append(f"bw-{args.bw_mode}")
    if getattr(args, "require_snc2", False):
        parts.append("snc2")
    if getattr(args, "require_non_snc", False):
        parts.append("non-snc")
    if getattr(args, "results", None):
        parts.append(Path(args.results).name)
    parts.append(datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    return "-".join(re.sub(r"[^A-Za-z0-9._]+", "-", str(part)).strip("-") for part in parts if part)


def plot_output(root, args, inputs):
    """Create a new plots directory for the parsed command line and record its inputs."""
    explicit = args.output if args is not None else None
    output = (Path(explicit) if explicit is not None else
              Path(root) / "plots" / run_name(args))
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / "plot-inputs.json").write_text(json.dumps({
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "results": {key: str(value) for key, value in inputs.items()},
    }, indent=2) + "\n")
    print(f"Plots directory: {output}", flush=True)
    return output


def restore_file(root, requested):
    if str(requested) != "latest":
        result = Path(requested).resolve()
    else:
        candidates = [(stamp, directory / "system-state-before.json")
                      for stamp, directory, _ in _runs(root, completed=False)
                      if (directory / "system-state-before.json").is_file()]
        if not candidates:
            raise RuntimeError(f"No saved system state in {Path(root) / 'results'}")
        result = max(candidates)[1]
    print(f"Restoring saved state: {result}", flush=True)
    return result
