"""Pluggable local process launch.

A backend starts a process on this machine. It is not a remote, container,
or privilege-escalation mechanism.
"""

from __future__ import annotations

import subprocess
from typing import Protocol


class CommandBackend(Protocol):
    """Start one local child process."""

    def spawn(
        self,
        args: tuple[str, ...] | str,
        *,
        cwd: str | None,
        env: dict[str, str] | None,
        stdin: int | None,
        stdout: int | None,
        stderr: int | None,
        shell: bool,
        start_new_session: bool,
        creationflags: int,
    ) -> subprocess.Popen[bytes]:
        """Start ``args`` and return the child process."""
        raise NotImplementedError


class SubprocessBackend:
    """The default backend. It uses ``subprocess.Popen``."""

    def spawn(
        self,
        args: tuple[str, ...] | str,
        *,
        cwd: str | None,
        env: dict[str, str] | None,
        stdin: int | None,
        stdout: int | None,
        stderr: int | None,
        shell: bool,
        start_new_session: bool,
        creationflags: int,
    ) -> subprocess.Popen[bytes]:
        """Start ``args`` with ``subprocess.Popen``."""
        return subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            shell=shell,
            start_new_session=start_new_session,
            creationflags=creationflags,
        )
