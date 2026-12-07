"""Append-only redacted execution history.

Each line is the JSON from ``CommandResult.to_json``. That encoding already
redacts configured secrets. The file is history of results, not a job queue
and not a scheduler.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from lupaxa.command_runner.exceptions import CommandConfigurationError
from lupaxa.command_runner.result import CommandResult

_LOCKS: dict[Path, threading.Lock] = {}
_GUARD = threading.Lock()


def append_history(path: Path, result: CommandResult) -> None:
    """Append one redacted result as a JSON line. Creates parent directories."""
    destination = path.expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    line = result.to_json()
    with _lock_for(destination), destination.open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.write("\n")


def read_history(path: Path) -> tuple[dict[str, object], ...]:
    """Return the JSON objects stored in ``path``. A missing file is empty."""
    source = path.expanduser()
    if not source.is_file():
        return ()
    rows: list[dict[str, object]] = []
    with _lock_for(source):
        text = source.read_text(encoding="utf-8")
    for line_number, line in enumerate(text.splitlines(), start=1):
        if line.strip() == "":
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CommandConfigurationError(f"history line {line_number} is not JSON") from exc
        if not isinstance(parsed, dict):
            raise CommandConfigurationError(f"history line {line_number} is not an object")
        rows.append(parsed)
    return tuple(rows)


def _lock_for(path: Path) -> threading.Lock:
    resolved = path.resolve()
    with _GUARD:
        lock = _LOCKS.get(resolved)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[resolved] = lock
        return lock
