"""Reads a URL, and tries again when the failure can be over in a moment.

A server that is too busy (HTTP 408, 429 or 5xx) or a connection that breaks says nothing about the packages, so on its
own it must not fail a build or a release. Any other error, such as a 404, is final and is raised at once.
"""

from __future__ import annotations

import http.client
import time
import urllib.error
import urllib.request

TIMEOUT = 30
# The seconds before the second, third and fourth try.
WAITS = (5, 15, 30)


def is_temporary(status: int) -> bool:
    """Whether an HTTP status can be another one a moment later: a timeout, too many requests, or a server error."""
    return status in (408, 429) or 500 <= status <= 599


def read(request: urllib.request.Request) -> bytes:
    """GETs a document. The error of the last try is the one that is raised."""
    for wait in WAITS:
        try:
            return _read_once(request)
        except urllib.error.HTTPError as error:
            if not is_temporary(error.code):
                raise
            reason = f"HTTP {error.code}"
        except (OSError, http.client.HTTPException) as error:
            # On one line: the runner reads a line that starts with :: as a command.
            reason = " ".join(str(error).split()) or type(error).__name__
        print(f"{request.full_url} could not be read ({reason}); trying again in {wait} s", flush=True)
        time.sleep(wait)
    return _read_once(request)


def _read_once(request: urllib.request.Request) -> bytes:
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()
