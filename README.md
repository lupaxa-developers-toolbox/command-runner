<p align="center">
  <a href="https://github.com/lupaxa-developers-toolbox">
    <img src="https://raw.githubusercontent.com/the-lupaxa-project/brand-assets/master/logos/organisations/developers-toolbox/readme-logo.png" alt="Developers Toolbox" />
  </a>
</p>

<h1 align="center">Command Runner</h1>

Command Runner is a dependency-free Python library for executing external commands.
It gives Lupaxa applications one interface for captured and streamed output, timeouts, retries, dry-run, and redaction, instead of each application wrapping `subprocess` itself.

The PyPI name is `lupaxa-command-runner`. The import path is `lupaxa.command_runner`. The console script is `command-runner`.

Commands are a sequence of strings. The first item is the executable. Shell execution stays off unless the caller opts in, so argument boundaries are preserved.

## Installation

```bash
pip install lupaxa-command-runner
```

Requires Python 3.11 or newer. There are no runtime dependencies.

From a checkout of this repository:

```bash
pip install -e .
```

`python -m lupaxa.command_runner` runs the same command as `command-runner`.

## Quick Start

```python
import sys

from lupaxa.command_runner import CommandRunner, run

result = run([sys.executable, "-c", "print('hello')"])
print(result.stdout)

runner = CommandRunner(timeout=30, check=True)
status = runner.run(["git", "status"], cwd=".")
print(status.success)
```

`check=True` raises when the command does not finish with an accepted exit code. The default is to return a result either way. `success_codes` defaults to `(0,)`. A later call can override one setting and keep the rest:

```python
from lupaxa.command_runner import CommandRunner

runner = CommandRunner(timeout=30, check=True)
diff = runner.run(["git", "diff"], check=False)
print(diff.returncode)
```

A non-zero exit stays on the result until you ask it to raise:

```python
import sys

from lupaxa.command_runner import CommandFailedError, run

failed = run([sys.executable, "-c", "raise SystemExit(1)"])
print(failed.success, failed.status.name, failed.returncode)

try:
    run([sys.executable, "-c", "raise SystemExit(1)"], check=True)
except CommandFailedError as exc:
    print(exc.result.returncode)
```

`result.raise_for_status()` raises for the same failures. It also raises for a dry run. `check=True` does not.

## Dry Run

```python
from lupaxa.command_runner import run

preview = run(["git", "push"], dry_run=True, check=True)
print(preview.dry_run, preview.returncode, preview.success, preview.attempts)
```

A dry run does not create a child process, does not invent an exit code, and is not a success. `attempts` is `0`.

## Output

The default mode is `capture`. `stdout` and `stderr` are strings when `text=True` (the default) and bytes when `text=False`.

```python
import sys

from lupaxa.command_runner import run

captured = run([sys.executable, "-c", "print('stored')"])
print(captured.stdout)

live = run([sys.executable, "-c", "print('live')"], output_mode="stream")
print(live.stdout)

gone = run([sys.executable, "-c", "print('gone')"], output_mode="discard")
print(gone.stdout)

passed = run([sys.executable, "-c", "print('passed through')"], output_mode="inherit")
print(passed.stdout)
```

`stream` writes each chunk as it arrives and still keeps the text on the result. `discard` and `inherit` leave `stdout` and `stderr` as `None`. `inherit` lets the child use the parent terminal.

```python
import sys

from lupaxa.command_runner import run

chunks: list[str] = []
called = run(
    [sys.executable, "-c", "print('callback')"],
    output_mode="callback",
    stdout_callback=chunks.append,
)
print(chunks)
print(called.stdout)
```

A callback receives text when `text=True` and bytes when `text=False`. The same mode applies to both streams. Pass `stderr_callback` for standard error. A callback that raises becomes `CommandCallbackError`.

```python
import sys

from lupaxa.command_runner import run

binary = run(
    [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'raw')"],
    text=False,
)
print(binary.stdout)

limited = run(
    [sys.executable, "-c", "print('x' * 1000)"],
    max_output_bytes=32,
)
print(limited.stdout_truncated, len(limited.stdout or ""))
```

`max_output_bytes` stops how much is stored. The child keeps running.

To log the outcome, pass your own logger. The library does not configure the root logger. Stream text is included only when `log_output=True`, and that text is redacted.

```python
import logging
import sys

from lupaxa.command_runner import run

log = logging.getLogger("commands")
log.setLevel(logging.DEBUG)
log.addHandler(logging.StreamHandler())

run(
    [sys.executable, "-c", "print('visible')"],
    logger=log,
    log_output=True,
)
```

## Timeouts

```python
import sys

from lupaxa.command_runner import CommandTimeoutError, run

try:
    run(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        timeout=0.2,
        termination_grace=0.1,
        check=True,
    )
except CommandTimeoutError as exc:
    print(exc.result.timed_out, exc.result.status.name)
```

`timeout` is seconds. The child is signalled, then given `termination_grace` seconds (default `2.0`), then killed.
Without `check=True` the same outcome comes back as a result and `timed_out` is true.

## Retries

`attempts` includes the first try. Exit codes are retried when they are listed, or when `retry_on_codes` is left as `None`, which means every unacceptable exit.
An empty tuple retries no exit code. Timeouts and other operational errors retry only when their exception type is listed.

```python
import sys

from lupaxa.command_runner import RetryPolicy, run

def before_retry(attempt: int, previous) -> None:
    print(attempt, previous.returncode)

policy = RetryPolicy(
    attempts=3,
    delay=0.1,
    backoff=2,
    retry_on_codes=(1,),
    on_retry=before_retry,
)
retried = run([sys.executable, "-c", "raise SystemExit(1)"], retry=policy)
print(retried.attempts, retried.success)
```

```python
import sys

from lupaxa.command_runner import CommandTimeoutError, RetryPolicy, run

timeouts = RetryPolicy(attempts=2, delay=0.1, retry_on_exceptions=(CommandTimeoutError,))
run(
    [sys.executable, "-c", "import time; time.sleep(30)"],
    timeout=0.2,
    termination_grace=0.1,
    retry=timeouts,
)
```

Retry a command only when running it again is safe. The final `duration` covers every attempt.

## Redaction

```python
import sys

from lupaxa.command_runner import RedactionPolicy, format_command, run

policy = RedactionPolicy(options=("--token",), env_names=("API_TOKEN",))
print(format_command(["tool", "--token", "super-secret", "--name", "demo"], redact=policy))
# tool --token '***' --name demo

hidden = run(
    [sys.executable, "-c", "import os; print(os.environ['API_TOKEN'])"],
    env={"API_TOKEN": "super-secret"},
    redact=policy,
)
print(hidden.stdout)
print("super-secret" in hidden.to_json())
```

`format_command` is for logs and error messages. It uses shell-style quoting, so the placeholder is shown as `'***'`.
`redact_values=("super-secret",)` is the short form when you only need exact values. The placeholder is `***`.

Captured `stdout` and `stderr` stay intact so the caller can use them.
`to_dict()`, `to_json()`, `repr`, logs, and exception text use the redacted form.
`result.command` is already redacted. The child still receives the original arguments and environment.

## Environment and Input

```python
import sys

from lupaxa.command_runner import run

child = run(
    [sys.executable, "-c", "import os; print(os.environ['JOB'])"],
    env={"JOB": "build", "HOME": None},
)
print(child.stdout)

isolated = run(
    [sys.executable, "-c", "import os; print(sorted(os.environ))"],
    env={"PATH": "/usr/bin"},
    inherit_env=False,
)
print(isolated.stdout)

upper = run(
    [sys.executable, "-c", "import sys; print(sys.stdin.read().strip().upper())"],
    input="hello\n",
)
print(upper.stdout)
```

`env` merges into the parent environment. A `None` value removes that name. `inherit_env=False` starts from the mapping you pass. The parent process environment and working directory stay unchanged.

Accepted exits can be wider than zero:

```python
import sys

from lupaxa.command_runner import run

special = run([sys.executable, "-c", "raise SystemExit(2)"], success_codes=(0, 2), check=True)
print(special.success)
```

Shell mode accepts one string and nothing else:

```python
from lupaxa.command_runner import run

run("echo hello", shell=True)
```

> **Note:** `shell=True` with a list raises `CommandConfigurationError`. The library does not join that list into a shell command.

## Several Commands

```python
import sys

from lupaxa.command_runner import run_many, run_parallel

commands = [
    [sys.executable, "-c", "print('one')"],
    [sys.executable, "-c", "print('two')"],
]
ordered = run_many(commands)
print([item.stdout for item in ordered])

together = run_parallel(commands, max_workers=2)
print([item.success for item in together])
```

Results stay in the original command order.
`stop_on_failure=True` is the default for `run_many`: a failure skips the commands that have not started.
`run_parallel(..., fail_fast=True)` cancels commands that have not started and terminates commands that are already running.
Cancelled commands use the `CANCELLED` status.

## Asyncio

```python
import asyncio
import sys

from lupaxa.command_runner import run_async

async def main() -> None:
    result = await run_async([sys.executable, "-c", "print('async')"])
    print(result.stdout)

asyncio.run(main())
```

Keywords match `run`. Cancelling the task terminates the child and then raises `CancelledError`.

## Pipelines

```python
import sys

from lupaxa.command_runner import run_pipeline

stages = [
    [sys.executable, "-c", "print('alpha')"],
    [sys.executable, "-c", "import sys; print(sys.stdin.read().upper(), end='')"],
]
piped = run_pipeline(stages)
print(piped[-1].stdout)
```

Each stage is its own argument sequence. The captured output of one stage is the input of the next.
Intermediate stages are captured. The last stage uses the output mode you passed. Each stage has its own timeout.
`stop_on_failure=True` skips later stages after a failure.

> **Note:** A pipeline rejects `shell=True`. A dry run records every stage and passes an empty string between them.

## Background Commands

```python
import sys

from lupaxa.command_runner import start

handle = start([sys.executable, "-c", "import time; time.sleep(30)"])
print(handle.poll())
try:
    handle.wait(timeout=0.1)
except TimeoutError:
    handle.terminate()
    stopped = handle.wait()
    print(stopped.status.name)
```

`poll` returns the result or `None`. `wait(timeout=...)` limits how long you block. That timeout does not stop the child. `terminate` does. The handle is a thread in this process, not a scheduled or detached job.

## Hooks, Metrics, and Resources

```python
import sys

from lupaxa.command_runner import ExecutionHooks, run

def started(command) -> None:
    print("start", command)

def finished(result) -> None:
    print(result.status.name, f"{result.duration:.3f}")

observed = run(
    [sys.executable, "-c", "print('hooked')"],
    hooks=ExecutionHooks(on_start=started, on_finish=finished),
)
print(observed.success)
```

`on_start` receives the redacted command, including for a dry run. `on_timeout` receives the attempt that timed out. `on_finish` receives the final result. A hook that raises becomes `CommandCallbackError`.

```python
import sys

from lupaxa.command_runner import CommandRunner

runner = CommandRunner()
runner.run([sys.executable, "-c", "print('counted')"])
runner.run([sys.executable, "-c", "print('skipped')"], dry_run=True)
print(runner.metrics.snapshot())
```

`CommandRunner` keeps an `ExecutionMetrics` object. Module-level `run` records metrics only when you pass `metrics=`. A dry run is neither a success nor a failure. A timeout counts as both `timed_out` and `failed`.

```python
import sys

from lupaxa.command_runner import run

sampled = run([sys.executable, "-c", "print('resources')"])
if sampled.resources is not None:
    print(sampled.resources.user_time, sampled.resources.system_time, sampled.resources.max_rss)
```

`max_rss` is bytes when the operating system provides it. Missing figures stay `None`.

## History

```python
import sys
from pathlib import Path

from lupaxa.command_runner import read_history, run

run(
    [sys.executable, "-c", "print('recorded')"],
    history_path="runs.jsonl",
    redact_values=("super-secret",),
)
for row in read_history(Path("runs.jsonl")):
    print(row["status"], row["command"])
```

Each finished command appends one JSON line from `to_json()`, so configured secrets are already removed. A missing file reads as an empty tuple. This file is a record of results, not a job queue.

## Configuration Files

`runner.toml`:

```toml
timeout = 30
check = true
cwd = "."
history_path = "runs.jsonl"

[retry]
attempts = 3
delay = 0.5
retry_on_codes = [1]

[redact]
values = ["super-secret"]
options = ["--token"]
env_names = ["API_TOKEN"]

[env]
JOB = "build"
```

```python
import sys

from lupaxa.command_runner import load_config, run

config = load_config("runner.toml")
configured = run(
    [sys.executable, "-c", "import os; print(os.environ['JOB'])"],
    cwd=config.cwd,
    env=config.env,
    timeout=config.timeout,
    check=config.check,
    retry=config.retry,
    redact=config.redact,
    history_path=config.history_path,
)
print(configured.stdout)
```

`.toml` and `.json` are accepted. Unknown keys raise `CommandConfigurationError`. Callbacks, loggers, hooks, backends, and metrics stay in code.

The same file works from the command line. Flags on the command override the file:

```bash
command-runner run --config runner.toml -- python -c "import os; print(os.environ['JOB'])"
```

## Finding an Executable

```python
from lupaxa.command_runner import exists, require, which

print(which("git"))
if exists("git"):
    print(require("git"))
```

`which` returns `None` when the name is not on `PATH`. `require` raises `CommandNotFoundError`.

## Command Line

```bash
command-runner run -- python -c "print('hello')"
command-runner run --timeout 5 --cwd . -- git status
command-runner run --capture -- python -c "print('stored')"
command-runner run --dry-run -- python -c "print('skipped')"
command-runner run --history runs.jsonl -- python -c "print('recorded')"
command-runner run --shell -- "python -c \"print(123)\""
command-runner which git
command-runner history runs.jsonl
```

`run` streams output as it arrives. `--capture` stores it and prints it when the command finishes. Put `--` before the command so its flags are not read as Command Runner flags.

A successful command exits `0`. Otherwise the process uses the child's exit code when there is one, and `1` when there is not. A dry run exits `1`. A missing command exits `2`.

## Optional Formatting

```python
import sys

from lupaxa.command_runner import format_resources, format_rss, format_status, run

result = run([sys.executable, "-c", "print('ok')"])
print(format_status(result))
if result.resources is not None and result.resources.max_rss is not None:
    print(format_rss(result.resources.max_rss))
    print(format_resources(result.resources))
```

`format_status` uses `lupaxa-ansicolour` when that package is installed and colour is enabled. `format_rss` uses `lupaxa-convert-size` the same way. Neither package is required. Without them the text stays plain.

## Security

Pass commands from untrusted input as argument sequences with `shell=False`. `shell=True` accepts only a string and runs the platform shell.

`format_command` is not an escaping or sanitisation mechanism, and it is not safe to feed back to a shell.

Anyone who can inspect processes can read command-line arguments. Prefer environment variables or another channel for secrets when that visibility matters. Redaction does not change what the child receives.

The library does not change the parent process and does not raise privileges.

## Platform Notes

On macOS and Linux the child starts in a new session. A timeout or cancellation signals that process group, waits for the grace period, then kills the group.

On Windows the library terminates the direct child and, when `taskkill` is available, its process tree.

Replacing the environment entirely can omit variables a program needs in order to start. On Windows that includes `SYSTEMROOT`.

The library does not manage an interactive terminal. A child that reads inherited standard input can wait for the parent terminal.

Peak memory is reported in bytes. Linux supplies that figure in kilobytes, and the library converts it. The sample describes the direct child.

## Development

```bash
make init
make python-install-dev
make python-check
```

`make python-check` runs Ruff, mypy, and pytest.

<a href="https://github.com/the-lupaxa-project">
  <img src="https://raw.githubusercontent.com/the-lupaxa-project/brand-assets/master/logos/components/footer-for-child-orgs.svg" alt="The Lupaxa Project Footer" width="100%" />
</a>
