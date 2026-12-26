"""Checks that a version that is already on nuget.org was built from the commit of this release.

nuget.org never replaces a version, and a push skips one that is there. That makes a re-run of a release safe. But when the
tag was replaced after its packages were pushed, the packages of the first commit stay on nuget.org, and the GitHub release
would get those of the second. So this runs before anything is published, and reads the commit that the .nuspec on nuget.org
names (<repository commit="...">, which the .NET SDK writes).

A package that nuget.org is still checking, for some minutes after its push, reads as one that is not there. So the push skips
only a package that this check saw, and one that nuget.org then turns out to have fails the release.

Environment:
  PACKAGE         package name without the .TUnit suffix, for example LogAssertions
  HAS_CORE        'true' when the repository ships the framework-agnostic core package, otherwise 'false'
  VERSION         the version of the packages
  COMMIT          the commit the tag points to, as verify_tag.py gives it: GITHUB_SHA can be that of the tag itself
  FLAT_CONTAINER  optional, the flat container base URL (default https://api.nuget.org/v3-flatcontainer/)
  GITHUB_OUTPUT   optional, receives present=<the IDs of the packages that are there, built from this commit>
Exit code 1 when a package was built from another commit, or does not name one, and when nuget.org cannot be read.
"""

from __future__ import annotations

import http.client
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from typing import Callable

import http_retry
from release_version import parse_flag

DEFAULT_FLAT_CONTAINER = "https://api.nuget.org/v3-flatcontainer/"
COMMIT_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

Fetch = Callable[[str], "bytes | None"]


def http_fetch(url: str) -> bytes | None:
    """GETs a document; None when there is none (HTTP 404)."""
    try:
        return http_retry.read(urllib.request.Request(url, headers={"User-Agent": "assertions-ci"}))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def nuspec_url(flat_container: str, package_id: str, version: str) -> str:
    """The address of a .nuspec: the flat container has IDs and versions in lower case."""
    name = package_id.lower()
    return f"{flat_container.rstrip('/')}/{name}/{version.lower()}/{name}.nuspec"


def commit_of(nuspec: bytes) -> str:
    """The commit a .nuspec names, with or without the nuspec namespace; empty when it names none."""
    repository = ET.fromstring(nuspec).find("{*}metadata/{*}repository")
    return "" if repository is None else repository.get("commit", "").strip().lower()


def check(package_ids: list[str], version: str, commit: str, fetch: Fetch, flat_container: str) -> tuple[list[str], list[str]]:
    """Prints what nuget.org has of each package; returns the packages it has from this commit, and the problems."""
    present = []
    problems = []
    for package_id in package_ids:
        nuspec = fetch(nuspec_url(flat_container, package_id, version))
        if nuspec is None:
            print(f"{package_id} {version} is not on nuget.org yet")
            continue
        published = commit_of(nuspec)
        if published == commit.lower():
            print(f"{package_id} {version} is on nuget.org, built from this commit")
            present.append(package_id)
        else:
            problems.append(f"{package_id} {version} is on nuget.org, built from {published or 'an unknown commit'}, and this "
                            f"run builds {commit}. A published version cannot be replaced: release a new version")
    return present, problems


def main(fetch: Fetch = http_fetch) -> int:
    try:
        package, version, commit = (os.environ[name] for name in ("PACKAGE", "VERSION", "COMMIT"))
        if not COMMIT_RE.fullmatch(commit):
            raise ValueError(f"COMMIT must be the full hash of a commit, got '{commit}'")
        core = [package] if parse_flag("HAS_CORE", os.environ.get("HAS_CORE", "true")) else []
        flat_container = os.environ.get("FLAT_CONTAINER", "").strip() or DEFAULT_FLAT_CONTAINER
        present, problems = check([*core, f"{package}.TUnit"], version, commit, fetch, flat_container)
    except (KeyError, OSError, ValueError, ET.ParseError, http.client.HTTPException) as error:
        present, problems = [], [f"Could not compare the packages with nuget.org: {' '.join(str(error).split())}"]
    for problem in problems:
        print(f"::error::{problem}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output and not problems:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"present={' '.join(present)}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
