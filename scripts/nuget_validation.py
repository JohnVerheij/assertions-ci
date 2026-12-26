#!/usr/bin/env python3
"""Runs Meziantou's NuGet package validation (meziantou.validate-nuget-package writes JSON) with a readable result.

Usage: nuget_validation.py <tool> <argument>...

Prints one line per package. For a package with errors it prints each kind of error once as a ::error annotation,
with how often it occurs and up to three examples, so a hundred source-path errors stay readable.

The tool reads every source file of the packages from GitHub, and the project and repository pages. It tries an address
up to five times within a few seconds, and waits 100 seconds for one that does not answer. When all it reports is
addresses that gave no answer, or one that can be over in a moment (HTTP 408, 429 or 5xx), the validation runs again
after a pause, up to three times. A missing source file (HTTP 404) is an error at once, and so is any other rule. For a
project or repository page the tool does not say what the answer was, so a wrong address runs again too.

Exit 1 when the tool reported any invalid package, failed, or its output is not the expected JSON.
"""
import json
import re
import subprocess
import sys
import time

import http_retry

MAX_EXAMPLES = 3
# The seconds before the second, third and fourth run.
WAITS = (15, 30, 60)
# No new run starts after this many seconds: with every address down a single run takes minutes, and the job has a limit.
LIMIT = 300
# Rule 52: the project or repository page. The message gives no reason. Rule 119: a source file, with the HTTP status or
# the error of the connection behind the address.
PAGE_RULE = 52
ADDRESS_RULES = (PAGE_RULE, 119)
NOT_ACCESSIBLE = re.compile(r"' is not accessible(?: \(HTTP status code = (\d+)\)|: .*)?$", re.DOTALL)


def _name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def report(result: dict) -> 'tuple[list[str], bool]':
    """The report lines and whether every package is valid."""
    lines = []
    valid = bool(result.get("IsValid"))
    for path, package in sorted(result.get("Packages", {}).items()):
        errors = package.get("Errors") or []
        if not errors:
            lines.append(f"OK    {_name(path)}")
            continue
        valid = False
        lines.append(f"FAIL  {_name(path)} ({len(errors)} error(s))")
        by_code: 'dict[object, list[dict]]' = {}
        for error in errors:
            by_code.setdefault(error.get("ErrorCode"), []).append(error)
        for code, group in by_code.items():
            examples = "; ".join(_example(error) for error in group[:MAX_EXAMPLES])
            more = f" (and {len(group) - MAX_EXAMPLES} more)" if len(group) > MAX_EXAMPLES else ""
            lines.append(f"::error::{_name(path)}: rule {code}, {len(group)}x: {examples}{more}")
    return lines, valid


def _example(error: dict) -> str:
    message = _message(error)
    file_name = error.get("FileName")
    help_text = error.get("HelpText")
    text = f"{message} [{file_name}]" if file_name else message
    return f"{text} ({help_text})" if help_text else text


def _message(error: dict) -> str:
    """The message on one line: the runner reads a line that starts with :: as a command."""
    return " ".join(str(error.get("Message", "")).split())


def is_temporary(error: dict) -> bool:
    """Whether an error is an address that can be read a moment later."""
    found = NOT_ACCESSIBLE.search(_message(error)) if error.get("ErrorCode") in ADDRESS_RULES else None
    return found is not None and (found.group(1) is None or http_retry.is_temporary(int(found.group(1))))


def temporary_errors(result: dict) -> 'list[dict]':
    """The errors, when each of them is temporary: with another one the validation fails anyway."""
    errors = [error for package in result.get("Packages", {}).values() for error in package.get("Errors") or []]
    return errors if all(is_temporary(error) for error in errors) else []


def validate(command: 'list[str]') -> 'tuple[int, dict | str]':
    """Runs the tool: its exit code, and its result, or its output when that is not JSON."""
    run = subprocess.run(command, stdout=subprocess.PIPE, check=False)
    raw = run.stdout.decode("utf-8-sig", errors="replace")
    try:
        return run.returncode, json.loads(raw)
    except json.JSONDecodeError:
        return run.returncode, raw


def main(argv: 'list[str]') -> int:
    if len(argv) < 3:
        print("usage: nuget_validation.py <tool> <argument>...")
        return 2
    start = time.monotonic()
    status, result = validate(argv[1:])
    for wait in WAITS:
        unread = [] if isinstance(result, str) else temporary_errors(result)
        if not unread or time.monotonic() - start + wait > LIMIT:
            break
        print(f"{len(unread)} address(es) could not be read, such as: {_message(unread[0])}. Trying again in {wait} s",
              flush=True)
        time.sleep(wait)
        status, result = validate(argv[1:])
    if isinstance(result, str):
        print(f"::error::The NuGet package validation did not write JSON (exit code {status}):")
        print(result)
        return 1
    lines, valid = report(result)
    print("\n".join(lines) if lines else "::error::The NuGet package validation reported no package")
    unread = temporary_errors(result)
    if any(error.get("ErrorCode") == PAGE_RULE for error in unread):
        print("::error::An address above still could not be read. Check that the project and repository addresses of the "
              "packages are right. When they are, re-run the failed jobs later.")
    elif unread:
        print("::error::The addresses above still gave no answer. That says nothing about the packages: re-run the failed "
              "jobs later.")
    elif valid and status:
        print(f"::error::The NuGet package validation exited with {status}")
    return 0 if valid and lines and not status else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
