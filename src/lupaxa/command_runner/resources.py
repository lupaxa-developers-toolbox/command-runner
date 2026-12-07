"""Child-process resource figures.

``max_rss`` is bytes. Linux reports that peak in kilobytes; this module
converts it. The figures describe the direct child. Descendants are included
only when the operating system attributes them to that wait. Windows uses
process times and the peak working set when the process handle is still open.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ResourceUsage:
    """CPU time and peak memory for one child, when the platform provides them."""

    user_time: float | None = None
    system_time: float | None = None
    max_rss: int | None = None

    def to_dict(self) -> dict[str, float | int | None]:
        """Return a JSON-compatible dictionary."""
        return {"user_time": self.user_time, "system_time": self.system_time, "max_rss": self.max_rss}


def poll_process(proc: subprocess.Popen[bytes]) -> tuple[int | None, ResourceUsage | None]:
    """Return the exit code once the child has exited, and resource figures on the first reap.

    Setting ``returncode`` here stops ``Popen`` from waiting again and dropping
    the resource record.
    """
    if proc.returncode is not None:
        return proc.returncode, None
    if os.name == "nt":
        code = proc.poll()
        if code is None:
            return None, None
        return code, _windows_usage(proc)
    wait4 = getattr(os, "wait4", None)
    if wait4 is None:
        return proc.poll(), None
    try:
        pid, status, raw = wait4(proc.pid, os.WNOHANG)
    except ChildProcessError:
        return proc.poll(), None
    if pid == 0:
        return None, None
    proc.returncode = _decode_wait_status(status)
    return proc.returncode, _usage_from_rusage(raw)


def _decode_wait_status(status: int) -> int:
    if os.WIFEXITED(status):
        return int(os.WEXITSTATUS(status))
    if os.WIFSIGNALED(status):
        return -int(os.WTERMSIG(status))
    return status


def _usage_from_rusage(raw: object) -> ResourceUsage:
    rss = getattr(raw, "ru_maxrss", None)
    max_rss = None if rss is None else _rss_bytes(int(rss))
    return ResourceUsage(user_time=float(getattr(raw, "ru_utime", 0.0)), system_time=float(getattr(raw, "ru_stime", 0.0)), max_rss=max_rss)


def _rss_bytes(value: int) -> int:
    if sys.platform.startswith("linux"):
        return value * 1024
    return value


def _windows_usage(proc: subprocess.Popen[bytes]) -> ResourceUsage | None:
    handle = getattr(proc, "_handle", None)
    if not isinstance(handle, int):
        return None
    kernel = _windll("kernel32")
    if kernel is None:
        return None
    created = _FileTime()
    exited = _FileTime()
    kernel_time = _FileTime()
    user_time = _FileTime()
    if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel_time), ctypes.byref(user_time)):
        return None
    return ResourceUsage(user_time=_filetime_seconds(user_time), system_time=_filetime_seconds(kernel_time), max_rss=_windows_peak_rss(handle))


class _FileTime(ctypes.Structure):
    _fields_ = (("low", ctypes.c_uint32), ("high", ctypes.c_uint32))


def _filetime_seconds(value: _FileTime) -> float:
    ticks = (int(value.high) << 32) | int(value.low)
    return ticks / 10_000_000


def _windll(name: str) -> Any:
    loader = getattr(ctypes, "WinDLL", None)
    if loader is None:
        return None
    try:
        return loader(name, use_last_error=True)
    except OSError:
        return None


def _windows_peak_rss(handle: int) -> int | None:
    class Counters(ctypes.Structure):
        _fields_ = (
            ("cb", ctypes.c_uint32),
            ("page_faults", ctypes.c_uint32),
            ("peak_working_set", ctypes.c_size_t),
            ("working_set", ctypes.c_size_t),
            ("quota_peak_paged_pool", ctypes.c_size_t),
            ("quota_paged_pool", ctypes.c_size_t),
            ("quota_peak_non_paged_pool", ctypes.c_size_t),
            ("quota_non_paged_pool", ctypes.c_size_t),
            ("pagefile", ctypes.c_size_t),
            ("peak_pagefile", ctypes.c_size_t),
        )

    psapi = _windll("psapi")
    if psapi is None:
        return None
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return None
    return int(counters.peak_working_set)
