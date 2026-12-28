"""System diagnostics and live telemetry helpers for BLACK DRANZER.

Uses `psutil` to report CPU, RAM, disk, battery (when available), network
status, top memory processes, uptime, and formatted local date/time.
"""

from __future__ import annotations

import os
import platform
import time
from dataclasses import dataclass
from datetime import datetime

import psutil


def _bytes_to_gb(num_bytes: int | float) -> float:
    return round(float(num_bytes) / (1024**3), 1)


def _format_uptime(seconds: float) -> str:
    total_seconds = max(0, int(seconds))
    days, rem = divmod(total_seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {minutes}m"
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


@dataclass(frozen=True)
class BatteryInfo:
    percent: float
    power_plugged: bool | None
    secs_left: int | None

    @property
    def status_label(self) -> str:
        if self.power_plugged is True:
            return "Charging" if self.percent < 100 else "Plugged In"
        if self.power_plugged is False:
            return "On Battery"
        return "Unknown"


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    name: str
    memory_mb: float


@dataclass(frozen=True)
class SystemSnapshot:
    cpu_percent: float
    cpu_cores_logical: int
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    disk_percent: float
    disk_used_gb: float
    disk_total_gb: float
    battery: BatteryInfo | None
    uptime_text: str
    date_text: str
    time_text: str
    platform_name: str
    timestamp_iso: str
    network_name: str = "Disconnected"
    network_connected: bool = False
    top_processes: tuple[ProcessInfo, ...] = ()

    def format_summary(self) -> str:
        lines = [
            f"Date & Time: {self.date_text} {self.time_text}",
            f"CPU Usage: {self.cpu_percent:.1f}% ({self.cpu_cores_logical} threads)",
            f"RAM Usage: {self.ram_used_gb:.1f} / {self.ram_total_gb:.1f} GB ({self.ram_percent:.1f}%)",
            f"Disk Usage: {self.disk_used_gb:.1f} / {self.disk_total_gb:.1f} GB ({self.disk_percent:.1f}%)",
            f"Network: {self.network_name}",
            f"Uptime: {self.uptime_text}",
        ]
        if self.battery is not None:
            lines.append(f"Battery: {self.battery.percent:.0f}% ({self.battery.status_label})")
        else:
            lines.append("Battery: Not available (desktop power)")
        if self.top_processes:
            top = ", ".join(f"{p.name} ({p.memory_mb:.0f} MB)" for p in self.top_processes[:3])
            lines.append(f"Top Memory: {top}")
        return "\n".join(lines)


class SystemDiagnostics:
    """Collects non-intrusive system telemetry using `psutil`."""

    def __init__(self, disk_path: str | None = None) -> None:
        if disk_path is not None:
            self.disk_path = disk_path
        elif os.name == "nt":
            system_drive = os.getenv("SystemDrive", "C:")
            self.disk_path = f"{system_drive}\\"
        else:
            self.disk_path = "/"
        psutil.cpu_percent(interval=None)

    def get_battery(self) -> BatteryInfo | None:
        try:
            battery = psutil.sensors_battery()
        except Exception:
            return None
        if battery is None:
            return None

        secs_left: int | None = None
        if battery.secsleft not in (
            psutil.POWER_TIME_UNKNOWN,
            psutil.POWER_TIME_UNLIMITED,
        ):
            secs_left = int(battery.secsleft)

        return BatteryInfo(
            percent=round(float(battery.percent), 1),
            power_plugged=battery.power_plugged,
            secs_left=secs_left,
        )

    def get_network_status(self) -> tuple[bool, str]:
        """Return `(connected, interface_label)` for the active network adapter."""
        try:
            stats = psutil.net_if_stats()
            active = [
                name
                for name, st in stats.items()
                if st.isup and "loopback" not in name.lower() and not name.lower().startswith("lo")
            ]
            if not active:
                return False, "Disconnected"
            # Prefer Wi-Fi or Ethernet labels cleanly.
            for preferred in ("wi-fi", "wifi", "wlan", "ethernet"):
                for name in active:
                    if preferred in name.lower():
                        return True, name
            return True, active[0]
        except Exception:
            return False, "Unknown"

    def get_top_processes(self, limit: int = 5) -> tuple[ProcessInfo, ...]:
        """Return the top memory-consuming processes."""
        items: list[ProcessInfo] = []
        try:
            for proc in psutil.process_iter(["pid", "name", "memory_info"]):
                try:
                    info = proc.info
                    mem_info = info.get("memory_info")
                    if mem_info is None:
                        continue
                    mb = float(mem_info.rss) / (1024**2)
                    name = (info.get("name") or "process").strip()
                    items.append(ProcessInfo(pid=int(info["pid"]), name=name, memory_mb=round(mb, 1)))
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
        except Exception:
            return ()
        items.sort(key=lambda p: p.memory_mb, reverse=True)
        return tuple(items[: max(1, limit)])

    def get_snapshot(
        self,
        cpu_interval: float | None = None,
        *,
        include_processes: bool = True,
    ) -> SystemSnapshot:
        now = datetime.now()
        cpu_percent = round(float(psutil.cpu_percent(interval=cpu_interval)), 1)
        cpu_cores = psutil.cpu_count(logical=True) or 1

        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(self.disk_path)
        battery = self.get_battery()
        net_connected, net_name = self.get_network_status()
        top_procs = self.get_top_processes(5) if include_processes else ()
        uptime_seconds = time.time() - psutil.boot_time()

        return SystemSnapshot(
            cpu_percent=cpu_percent,
            cpu_cores_logical=cpu_cores,
            ram_percent=round(float(memory.percent), 1),
            ram_used_gb=_bytes_to_gb(memory.used),
            ram_total_gb=_bytes_to_gb(memory.total),
            disk_percent=round(float(disk.percent), 1),
            disk_used_gb=_bytes_to_gb(disk.used),
            disk_total_gb=_bytes_to_gb(disk.total),
            battery=battery,
            uptime_text=_format_uptime(uptime_seconds),
            date_text=now.strftime("%A, %d %b %Y"),
            time_text=now.strftime("%I:%M:%S %p"),
            platform_name=f"{platform.system()} {platform.release()}",
            timestamp_iso=now.isoformat(timespec="seconds"),
            network_name=net_name,
            network_connected=net_connected,
            top_processes=top_procs,
        )


def format_current_datetime() -> tuple[str, str]:
    now = datetime.now()
    return now.strftime("%A, %d %b %Y"), now.strftime("%I:%M:%S %p")
