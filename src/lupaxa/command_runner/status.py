"""Execution status and output mode."""

from __future__ import annotations

from enum import Enum


class CommandStatus(Enum):
    """Final state of one command attempt."""

    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"
    NOT_FOUND = "not_found"
    PERMISSION_DENIED = "permission_denied"
    DRY_RUN = "dry_run"
    CANCELLED = "cancelled"
    ERROR = "error"


class OutputMode(Enum):
    """How standard output and standard error are consumed."""

    CAPTURE = "capture"
    STREAM = "stream"
    INHERIT = "inherit"
    DISCARD = "discard"
    CALLBACK = "callback"
