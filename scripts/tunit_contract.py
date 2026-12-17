"""Decides whether a package release runs the TUnit contract tests, and on which TUnit version.

A release raises the minimum TUnit version for its consumers, so it runs tests/TUnitContract on exactly the version the
package builds with. These tests are pinned to the oldest TUnit version that has every fix they cover. A package on an
older version skips them: a fix that version does not have yet is not a regression, and the assertions-ci release of that
time checked it.

Usage: tunit_contract.py <Directory.Packages.props of the package> <TUnitContract.csproj>
Environment:
  GITHUB_OUTPUT  optional, receives version=<TUnit version of the package> and run=<true|false>
Exit code 1 when a file does not give exactly one TUnit version.
"""

from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET

from dependency_minimums import version_key


def tunit_version(path: str, element: str) -> str:
    """The one version that every TUnit package has in <element Include="TUnit..." Version="..." />."""
    versions = {node.get("Version") for node in ET.parse(path).getroot().iter(element)
                if (node.get("Include") or "").split(".")[0] == "TUnit"}
    if len(versions) != 1 or None in versions:
        found = ", ".join(sorted(str(version) for version in versions)) or "none"
        raise ValueError(f"{path}: expected one version for all TUnit packages, found {found}")
    return versions.pop()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("::error::usage: tunit_contract.py <Directory.Packages.props> <TUnitContract.csproj>")
        return 1
    try:
        package, pinned = tunit_version(argv[0], "PackageVersion"), tunit_version(argv[1], "PackageReference")
        run = version_key(package) >= version_key(pinned)
    except (OSError, ET.ParseError, ValueError) as error:
        print(f"::error::{error}")
        return 1
    if run:
        print(f"The TUnit contract tests run on TUnit {package}.")
    else:
        print(f"::notice::The TUnit contract tests need TUnit {pinned}; this package is on {package}, so they are skipped.")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"version={package}\nrun={'true' if run else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
