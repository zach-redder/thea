"""How the computer she runs on is doing, for when she comes up with it."""

from __future__ import annotations

from dataclasses import dataclass

import psutil

GB = 1024**3
NEARLY_FULL = 0.1  # of the disk is left


@dataclass(frozen=True)
class Disk:
    name: str
    free: float  # GB
    size: float


@dataclass(frozen=True)
class Machine:
    cpu: float  # percent
    memory_used: float  # GB
    memory: float
    disks: list[Disk]


def read_machine() -> Machine:
    """Takes a second: that's how long it watches the processor."""
    disks = []
    for part in psutil.disk_partitions():
        if "cdrom" in part.opts or "removable" in part.opts or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:  # locked, or just unplugged
            continue
        disks.append(Disk(part.device.rstrip("\\/") or part.device, usage.free / GB, usage.total / GB))
    memory = psutil.virtual_memory()
    return Machine(psutil.cpu_percent(interval=1), (memory.total - memory.available) / GB, memory.total / GB, disks)


def machine_lines(found: Machine) -> list[str]:
    lines = [
        f"Processor at {found.cpu:.0f}%, {found.memory_used:.0f} of {found.memory:.0f} GB memory in use.",
    ]
    for disk in found.disks:
        if disk.free < disk.size * NEARLY_FULL:
            lines.append(f"Drive {disk.name} is nearly full, {disk.free:.0f} GB left.")
        else:
            lines.append(f"Drive {disk.name} {disk.free:.0f} GB free.")
    return lines
