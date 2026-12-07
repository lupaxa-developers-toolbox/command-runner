"""Locate executables using the operating system's PATH rules."""

from __future__ import annotations

import shutil

from lupaxa.command_runner.exceptions import CommandNotFoundError


def which(name: str) -> str | None:
    """Return the path to ``name``, or ``None`` when it cannot be found."""
    if not isinstance(name, str) or name == "":
        return None
    return shutil.which(name)


def exists(name: str) -> bool:
    """Return whether ``name`` can be located as an executable."""
    return which(name) is not None


def require(name: str) -> str:
    """Return the path to ``name``, or raise ``CommandNotFoundError``."""
    found = which(name)
    if found is None:
        rendered = name if isinstance(name, str) and name else "<empty>"
        raise CommandNotFoundError(f"executable not found: {rendered}")
    return found
