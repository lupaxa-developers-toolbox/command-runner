"""Optional formatting that uses other Lupaxa libraries when they are installed.

``lupaxa-ansicolour`` colours a status line. ``lupaxa-convert-size`` renders
a memory size. Neither package is required. When one is missing, the text
stays plain.
"""

from __future__ import annotations

from lupaxa.command_runner.resources import ResourceUsage
from lupaxa.command_runner.result import CommandResult


def format_status(result: CommandResult) -> str:
    """Return a one-line status. Colour it when ansicolour is installed and enabled."""
    text = f"{result.status.name} {result.duration:.3f}s"
    if result.resources is not None and result.resources.max_rss is not None:
        text = f"{text} rss={format_rss(result.resources.max_rss)}"
    return _paint(text, success=result.success)


def format_rss(num_bytes: int) -> str:
    """Return a short memory size. Uses convert-size when that library is installed."""
    converted = _convert_kib(num_bytes)
    if converted is None:
        return f"{num_bytes} B"
    return f"{converted:.1f} KiB"


def _paint(text: str, *, success: bool) -> str:
    try:
        from lupaxa.ansicolour import FG, colour
    except ImportError:
        return text
    code = FG.GREEN if success else FG.RED
    return colour(text, code)


def _convert_kib(num_bytes: int) -> float | None:
    try:
        from lupaxa.convert_size import convert_size
    except ImportError:
        return None
    return float(convert_size(num_bytes, "B", "KiB"))


def format_resources(usage: ResourceUsage) -> str:
    """Return a plain description of one resource sample."""
    rss = "unknown" if usage.max_rss is None else format_rss(usage.max_rss)
    user = "unknown" if usage.user_time is None else f"{usage.user_time:.3f}s"
    system = "unknown" if usage.system_time is None else f"{usage.system_time:.3f}s"
    return f"user={user} system={system} rss={rss}"
