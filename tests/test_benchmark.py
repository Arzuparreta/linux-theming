"""Tests for the isolated runtime benchmark harness and comparator."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from linux_theming import configuration, integrations, inventory, wallpaper_startup
from linux_theming.paths import Paths

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("benchmark_harness", REPO / "scripts/benchmark.py")
BENCHMARK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCHMARK)

# Minimal 1x1 RGB PNG for fixture construction without requiring Pillow in unit tests.
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class BenchmarkIsolationTests(unittest.TestCase):
    def test_worker_refuses_uncapped_cgroup_without_creating_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "benchmark-fixture.json").write_text("{}")
            with (
                patch.object(BENCHMARK, "cgroup", return_value={"cpu.max": "max 100000"}),
                self.assertRaisesRegex(ValueError, "capped CPU cgroup"),
            ):
                BENCHMARK.verify_worker_isolation(root)
            self.assertEqual([p.name for p in root.iterdir()], ["benchmark-fixture.json"])

    def test_worker_refuses_inherited_desktop_or_sockets_without_creating_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "benchmark-fixture.json").write_text("{}")
            base_env = BENCHMARK.worker_env(root)
            with (
                patch.object(BENCHMARK, "cgroup", return_value={"cpu.max": "20000 20000"}),
                patch.dict(os.environ, {**base_env, "PATH": "/usr/bin"}, clear=True),
                self.assertRaisesRegex(ValueError, "disposable HOME/XDG/PATH/bus"),
            ):
                BENCHMARK.verify_worker_isolation(root)
            for sock_var in ("I3SOCK", "SWAYSOCK", "HYPRLAND_INSTANCE_SIGNATURE", "NIRI_SOCKET"):
                with (
                    patch.object(BENCHMARK, "cgroup", return_value={"cpu.max": "20000 20000"}),
                    patch.dict(os.environ, {**base_env, sock_var: "/tmp/real.sock"}, clear=True),
                    self.assertRaisesRegex(ValueError, "disposable HOME/XDG/PATH/bus"),
                ):
                    BENCHMARK.verify_worker_isolation(root)
            self.assertEqual([p.name for p in root.iterdir()], ["benchmark-fixture.json"])


class PopulatedFixtureTests(unittest.TestCase):
    def test_populated_fixture_passes_all_inspections_and_wm_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            assets = base / "assets"
            assets.mkdir()
            (assets / "4k.png").write_bytes(TINY_PNG)
            root = base / "home"
            BENCHMARK.build_populated_fixture(root, assets, "4k.png")
            env = BENCHMARK.worker_env(root)
            with patch.dict(os.environ, env, clear=True):
                paths = Paths.current()
                for component in sorted(integrations.FILES):
                    report = integrations.inspect(paths, component)
                    self.assertEqual(report["issues"], [], f"{component} had issues: {report['issues']}")
                for component in ("kitty", "ghostty"):
                    target = inventory.config_target(paths, component)
                    report = configuration.inspect(paths, component, target)
                    self.assertEqual(report["issues"], [], f"{component} had issues: {report['issues']}")
                for wm, rel in (
                    ("i3", "config/i3/config"),
                    ("sway", "config/sway/config"),
                    ("hyprland", "config/hypr/hyprland.conf"),
                    ("niri", "config/niri/config.kdl"),
                    ("openbox", "config/openbox/autostart"),
                ):
                    spec = wallpaper_startup.TARGETS[wm]
                    wallpaper_startup.validate_config(wm, spec["kind"], (root / rel).read_text())


class ComparatorTests(unittest.TestCase):
    def test_compare_summaries_classifications_and_formatting(self):
        def stat(med, low, high, unit="ms"):
            return {"n": 5, "median": med, "mean": med, "min": low, "max": high, "p95": high, "unit": unit}

        base = {
            "version": "0.11.1",
            "commit": "aaaaaaaa1111",
            "cpu_model": "Test CPU",
            "repeats": 5,
            "groups": {
                "reads": {
                    "cases": {
                        "tmpfs": {
                            "fast.wall_ms": stat(100.0, 95.0, 105.0),
                            "slow.wall_ms": stat(50.0, 48.0, 52.0),
                            "same.wall_ms": stat(20.0, 19.0, 21.0),
                            "overlap_fast.wall_ms": stat(100.0, 80.0, 110.0),
                            "only_base.wall_ms": stat(10.0, 9.0, 11.0),
                        }
                    }
                },
                "imports": {
                    "cases": {"python_empty": {"wall_ms": stat(12.0, 11.0, 13.0)}},
                    "importtime_top_cumulative": [{"module": "sys", "cumulative_ms": 1.0, "self_ms": 1.0}],
                },
            },
        }
        cand = {
            "version": "0.12.0",
            "commit": "bbbbbbbb2222",
            "cpu_model": "Test CPU",
            "repeats": 5,
            "groups": {
                "reads": {
                    "cases": {
                        "tmpfs": {
                            "fast.wall_ms": stat(60.0, 55.0, 65.0),
                            "slow.wall_ms": stat(75.0, 70.0, 80.0),
                            "same.wall_ms": stat(20.5, 19.5, 21.5),
                            "overlap_fast.wall_ms": stat(85.0, 75.0, 96.0),
                            "only_cand.wall_ms": stat(10.0, 9.0, 11.0),
                        }
                    }
                },
                "imports": {
                    "cases": {"python_empty": {"wall_ms": stat(12.1, 11.5, 13.0)}},
                    "importtime_top_cumulative": [{"module": "sys", "cumulative_ms": 1.0, "self_ms": 1.0}],
                },
            },
        }
        comp = BENCHMARK.compare_summaries(base, cand, threshold=5.0)
        by_metric = {(r["group"], r["metric"]): r for r in comp["rows"]}
        self.assertEqual(by_metric[("reads", "fast.wall_ms")]["verdict"], "FASTER")
        self.assertEqual(by_metric[("reads", "fast.wall_ms")]["delta_pct"], -40.0)
        self.assertEqual(by_metric[("reads", "slow.wall_ms")]["verdict"], "SLOWER")
        self.assertEqual(by_metric[("reads", "slow.wall_ms")]["delta_pct"], 50.0)
        self.assertEqual(by_metric[("reads", "same.wall_ms")]["verdict"], "unchanged")
        self.assertEqual(by_metric[("reads", "overlap_fast.wall_ms")]["verdict"], "likely_faster")
        self.assertNotIn(("reads", "only_base.wall_ms"), by_metric)
        self.assertNotIn(("reads", "only_cand.wall_ms"), by_metric)
        self.assertEqual(comp["counts"], {
            "FASTER": 1, "likely_faster": 1, "unchanged": 2, "likely_slower": 0, "SLOWER": 1,
        })

        md = BENCHMARK.format_comparison(base, cand, comp, markdown=True)
        self.assertIn("### Top Regressions", md)
        self.assertIn("### Top Speedups", md)
        self.assertIn("| reads | tmpfs | fast.wall_ms | 100.000 | 60.000 | -40.00% | FASTER |", md)

        filtered = BENCHMARK.compare_summaries(base, cand, threshold=5.0, groups=["imports"])
        self.assertEqual(len(filtered["rows"]), 1)
