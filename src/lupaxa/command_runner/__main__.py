"""``python -m lupaxa.command_runner``."""

from __future__ import annotations

import sys

from lupaxa.command_runner.cli import main

if __name__ == "__main__":
    sys.exit(main())
