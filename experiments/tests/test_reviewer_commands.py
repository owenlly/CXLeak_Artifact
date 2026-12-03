"""Check result isolation and parse every documented reviewer command safely."""
import contextlib
import io
import json
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

EXPERIMENTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXPERIMENTS))
from reviewer_common import select_results, restore_file, plot_output, case_directory, run_name


class CaseDirectory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_live_run_selects_the_requested_device(self):
        for device in ("dimm", "asic-cxl-1", "asic-cxl-2"):
            (self.root / device).mkdir()
        self.assertEqual(case_directory(self.root, "asic-cxl-2"), self.root / "asic-cxl-2")

    def test_categorized_reference_does_not_need_a_duplicate_device_layer(self):
        device = self.root / "asic-cxl-1"
        device.mkdir()
        self.assertEqual(case_directory(device, "asic-cxl-1"), device)
        with self.assertRaises(FileNotFoundError):
            case_directory(device, "asic-cxl-2")

    def test_existing_nested_layout_remains_readable(self):
        directory = self.root / "traffic"
        (directory / "traffic").mkdir(parents=True)
        self.assertEqual(case_directory(directory, "traffic"), directory / "traffic")


class ResultSelection(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.quiet = contextlib.redirect_stdout(io.StringIO())
        self.quiet.__enter__()
        self.addCleanup(self.quiet.__exit__, None, None, None)

    def run_record(self, name, day, *, devices=("dimm",), mode="read",
                   snc2=False, complete=True, host=None, state=False, scopes=()):
        directory = self.root / "results" / name
        directory.mkdir(parents=True)
        stamp = f"2026-12-{day:02d}T12:00:00+00:00"
        info = {"hostname": host or platform.node(), "started_utc": stamp,
                "devices": list(devices), "parameters": {"BW_RW": mode}, "snc2": snc2,
                "scopes": list(scopes)}
        (directory / "environment.json").write_text(json.dumps(info))
        if complete:
            (directory / "completed.json").write_text(json.dumps({"completed_utc": stamp}))
        if state:
            (directory / "system-state-before.json").write_text("{}")
        return directory

    def test_device_and_incomplete_runs_are_isolated(self):
        wanted = self.run_record("dimm", 1)
        self.run_record("cxl-newer", 2, devices=("asic-cxl-1",))
        self.run_record("dimm-incomplete", 3, complete=False)
        self.assertEqual(select_results(self.root, devices=["dimm"]), wanted)

    def test_mode_and_snc_state_are_isolated(self):
        read = self.run_record("read", 1)
        write = self.run_record("write", 2, mode="write", snc2=True)
        self.assertEqual(select_results(self.root, bw_mode="read"), read)
        self.assertEqual(select_results(self.root, snc2=False), read)
        self.assertEqual(select_results(self.root, bw_mode="write", snc2=True), write)

    def test_newest_complete_and_all_device_runs(self):
        self.run_record("old", 1)
        both = self.run_record("all", 2, devices=("dimm", "asic-cxl-2"))
        self.assertEqual(select_results(self.root, devices=["dimm"]), both)
        self.assertEqual(select_results(self.root, devices=["dimm", "asic-cxl-2"]), both)

    def test_figure_scopes_are_isolated(self):
        channel = self.run_record("channel", 1, scopes=("channel",))
        cpu = self.run_record("cpu", 2, scopes=("cpu",))
        traffic = self.run_record("traffic", 3, scopes=("traffic",))
        latency = self.run_record("latency", 4, scopes=("latency",))
        self.assertEqual(select_results(self.root, scope="channel"), channel)
        self.assertEqual(select_results(self.root, scope="cpu"), cpu)
        self.assertEqual(select_results(self.root, scope="traffic"), traffic)
        self.assertEqual(select_results(self.root, scope="latency"), latency)

    def test_no_fallback_to_archives_or_foreign_hosts(self):
        self.run_record("foreign", 1, host="different-host")
        (self.root / "reference_data").mkdir()
        with self.assertRaises(RuntimeError):
            select_results(self.root, devices=["dimm"])

    def test_restore_uses_latest_started_even_if_incomplete(self):
        self.run_record("completed", 1, state=True)
        interrupted = self.run_record("interrupted", 2, state=True, complete=False)
        self.assertEqual(restore_file(self.root, "latest"), interrupted / "system-state-before.json")

    def test_explicit_reference_bundle_preserves_case_selection_off_host(self):
        import shutil
        reference = self.root / "reference_data"
        reference.mkdir()
        entries = []
        for name, options in (("baseline", {"host": "titan"}),
                              ("snc", {"snc2": True, "mode": "write", "host": "titan"})):
            run = self.run_record(name, 1, **options)
            shutil.move(str(run), reference / name)
            entries.append({"path": name, "derived_scopes": ["device"]})
        (reference / "index.json").write_text(json.dumps({
            "format": "cxleak-reference-runs-v1", "runs": entries}))
        self.assertEqual(select_results(self.root, reference, snc2=False, bw_mode="read", scope="device"),
                         reference / "baseline")
        self.assertEqual(select_results(self.root, reference, snc2=True, bw_mode="write"),
                         reference / "snc")
        with self.assertRaises(RuntimeError):
            select_results(self.root, reference, devices=["asic-cxl-2"])
        with self.assertRaises(RuntimeError):
            select_results(self.root, devices=["dimm"])
        (reference / "snc/completed.json").unlink()
        with self.assertRaises(FileNotFoundError):
            select_results(self.root, reference, snc2=True)

    def test_reference_bundle_rejects_paths_outside_its_directory(self):
        reference = self.root / "reference_data"
        reference.mkdir()
        self.run_record("outside", 1)
        (reference / "index.json").write_text(json.dumps({
            "format": "cxleak-reference-runs-v1", "runs": [{"path": "../results/outside"}]}))
        with self.assertRaises(ValueError):
            select_results(self.root, reference)

    def test_replot_creates_new_output_and_records_input(self):
        source = self.run_record("dimm", 1)
        first = plot_output(self.root, None, {"dimm": source})
        second = plot_output(self.root, None, {"dimm": source})
        self.assertNotEqual(first, second)
        record = json.loads((first / "plot-inputs.json").read_text())
        self.assertEqual(record["results"]["dimm"], str(source))

    def test_directories_are_named_after_what_was_run(self):
        from argparse import Namespace
        stamp = r"-\d{8}-\d{6}-\d{6}$"
        cases = [
            (Namespace(device="dimm", output=None), "dimm"),
            (Namespace(device="asic-cxl-1", scope="cross-vm", output=None), "asic-cxl-1-cross-vm"),
            (Namespace(bw_mode="write", output=None), "bw-write"),
            (Namespace(device="all", require_snc2=True, require_non_snc=False), "all-snc2"),
            (Namespace(device="all", scope=None, results=Path("reference_data")),
             "all-reference_data"),
            (Namespace(results=self.root / "reference_data", output=None), "reference_data"),
        ]
        for args, label in cases:
            with self.subTest(label=label):
                self.assertRegex(run_name(args), "^" + re.escape(label) + stamp)
        self.assertRegex(run_name(None), "^" + stamp[1:])
        source = self.run_record("dimm", 1)
        plots = plot_output(self.root, Namespace(device="dimm", output=None), {"dimm": source})
        self.assertRegex(plots.name, "^dimm" + stamp)
        self.assertEqual(plots.parent, (self.root / "plots").resolve())
        chosen = self.root / "elsewhere"
        self.assertEqual(plot_output(self.root, Namespace(device="dimm", output=chosen), {}),
                         chosen.resolve())


class DocumentedCommands(unittest.TestCase):
    @staticmethod
    def readmes():
        """READMEs that give reviewer commands, as selected by the smoke test."""
        import quick_check
        return list(quick_check.experiment_readmes())

    @staticmethod
    def commands(readme):
        """Shell-parsed command lines from the README's sh blocks, without comments."""
        for block in re.findall(r"```sh\n(.*?)```", readme.read_text(), re.S):
            for line in block.splitlines():
                argv = shlex.split(line, comments=True)
                if argv:
                    yield line, argv

    def test_readmes_keep_the_shared_command_convention(self):
        readmes = self.readmes()
        self.assertGreater(len(readmes), 20)
        for readme in readmes:
            text = readme.read_text()
            live = (readme.parent / "run.py").is_file()
            changes_settings = "sudo python3 run.py" in text
            headings = ["Plot", "Expected results"]
            if live:
                headings.append("Run")
            if changes_settings:
                headings.append("After a hard interruption")
            with self.subTest(readme=str(readme)):
                for heading in headings:
                    self.assertIn(f"## {heading}\n", text)
                self.assertNotRegex(text, r"your-|run1|\$[A-Z]|/home/")
                restores = 0
                for _, argv in self.commands(readme):
                    if "python3" not in argv:
                        continue
                    self.assertNotIn("--output", argv)
                    self.assertNotIn("--remote-results", argv)
                    if "--results" in argv:
                        self.assertEqual(argv[argv.index("--results") + 1], "reference_data")
                    restores += argv[-2:] == ["--restore", "latest"]
                self.assertEqual(restores, 1 if changes_settings else 0)

    def test_every_python_command_parses_without_running_measurements(self):
        # Stop immediately after argument parsing, before hardware or output changes,
        # and report the directory name the command would use.
        wrapper = f'''import argparse, runpy, sys
sys.path.insert(0, {str(EXPERIMENTS)!r})
import reviewer_common
original = argparse.ArgumentParser.parse_args
def parse_only(self, *args, **kwargs):
    print("DIRECTORY", reviewer_common.run_name(original(self, *args, **kwargs)))
    raise SystemExit(0)
argparse.ArgumentParser.parse_args = parse_only
sys.argv = sys.argv[1:]
sys.path.insert(0, ".")
runpy.run_path(sys.argv[0], run_name="__main__")
'''
        checked = 0
        for readme in self.readmes():
            for line, argv in self.commands(readme):
                if argv[:1] == ["sudo"]:
                    argv = argv[1:]
                if argv[0] != "python3":
                    continue
                # Environment setup is not an experiment entry point.
                if argv[1:3] in (["-m", "venv"], ["-m", "pip"]):
                    continue
                with self.subTest(readme=str(readme), command=line):
                    result = subprocess.run([sys.executable, "-c", wrapper, *argv[1:]],
                                            cwd=readme.parent, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    creates_directory = (argv[1] in ("run.py", "plot.py") and
                                         not {"--check", "--restore", "--build"} & set(argv))
                    if creates_directory:
                        # The directory is named after the selected options, then the time.
                        name = result.stdout.rsplit("DIRECTORY ", 1)[1].strip()
                        self.assertRegex(name, r"^[A-Za-z0-9._-]+-\d{8}-\d{6}-\d{6}$")
                        for option in ("--device", "--scope", "--results"):
                            if option in argv:
                                self.assertIn(argv[argv.index(option) + 1], name)
                checked += 1
        self.assertGreater(checked, 100)

    def test_smoke_test_selects_only_commands_that_need_no_sudo(self):
        import quick_check
        selected = [(kind, argv) for readme in self.readmes()
                    for kind, argv in quick_check.safe_commands(readme, True, True)]
        self.assertGreater(sum(kind == "check" for kind, _ in selected), 20)
        self.assertGreater(sum(kind == "plot" for kind, _ in selected), 30)
        for kind, argv in selected:
            with self.subTest(command=argv):
                self.assertNotIn("--restore", argv)
                if kind == "check":
                    self.assertIn("--check", argv)
                else:
                    self.assertEqual(argv[0], "plot.py")


if __name__ == "__main__":
    unittest.main()
