"""Unit tests for system.diagnostics."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from system.diagnostics import BatteryInfo, SystemDiagnostics, format_current_datetime


class TestSystemDiagnostics(unittest.TestCase):
    def test_snapshot_with_battery(self) -> None:
        fake_mem = SimpleNamespace(
            percent=48.2,
            used=8 * 1024**3,
            total=16 * 1024**3,
        )
        fake_disk = SimpleNamespace(
            percent=55.0,
            used=220 * 1024**3,
            total=400 * 1024**3,
        )
        fake_battery = SimpleNamespace(
            percent=82.4,
            power_plugged=True,
            secsleft=-2,
        )

        with (
            patch("system.diagnostics.psutil.cpu_percent", return_value=23.5),
            patch("system.diagnostics.psutil.cpu_count", return_value=12),
            patch("system.diagnostics.psutil.virtual_memory", return_value=fake_mem),
            patch("system.diagnostics.psutil.disk_usage", return_value=fake_disk),
            patch("system.diagnostics.psutil.sensors_battery", return_value=fake_battery),
            patch("system.diagnostics.psutil.boot_time", return_value=1000.0),
            patch("system.diagnostics.time.time", return_value=4660.0),
        ):
            diag = SystemDiagnostics(disk_path="C:\\")
            snap = diag.get_snapshot()

        self.assertEqual(snap.cpu_percent, 23.5)
        self.assertEqual(snap.cpu_cores_logical, 12)
        self.assertEqual(snap.ram_used_gb, 8.0)
        self.assertEqual(snap.ram_total_gb, 16.0)
        self.assertEqual(snap.uptime_text, "1h 1m")
        self.assertIsNotNone(snap.battery)
        self.assertEqual(snap.battery.status_label, "Charging")
        self.assertIn("Battery: 82% (Charging)", snap.format_summary())

    def test_snapshot_without_battery_handles_desktop_gracefully(self) -> None:
        fake_mem = SimpleNamespace(percent=30.0, used=4 * 1024**3, total=16 * 1024**3)
        fake_disk = SimpleNamespace(percent=20.0, used=100 * 1024**3, total=500 * 1024**3)

        with (
            patch("system.diagnostics.psutil.cpu_percent", return_value=5.0),
            patch("system.diagnostics.psutil.cpu_count", return_value=8),
            patch("system.diagnostics.psutil.virtual_memory", return_value=fake_mem),
            patch("system.diagnostics.psutil.disk_usage", return_value=fake_disk),
            patch("system.diagnostics.psutil.sensors_battery", return_value=None),
            patch("system.diagnostics.psutil.boot_time", return_value=0.0),
            patch("system.diagnostics.time.time", return_value=90060.0),
        ):
            diag = SystemDiagnostics(disk_path="C:\\")
            snap = diag.get_snapshot()

        self.assertIsNone(snap.battery)
        self.assertEqual(snap.uptime_text, "1d 1h 1m")
        self.assertIn("Not available", snap.format_summary())

    def test_battery_info_labels(self) -> None:
        self.assertEqual(BatteryInfo(100, True, None).status_label, "Plugged In")
        self.assertEqual(BatteryInfo(40, False, 3600).status_label, "On Battery")
        self.assertEqual(BatteryInfo(50, None, None).status_label, "Unknown")

    def test_format_current_datetime_returns_non_empty_strings(self) -> None:
        date_text, time_text = format_current_datetime()
        self.assertTrue(len(date_text) > 0)
        self.assertTrue(len(time_text) > 0)


if __name__ == "__main__":
    unittest.main()
