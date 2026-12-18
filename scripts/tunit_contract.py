"""Decides whether a package release runs the TUnit contract tests, and on which TUnit version.

A release raises the minimum TUnit version for its consumers, so it runs tests/TUnitContract on exactly the minimum that
the packed adapter declares: that is what consumers get, whatever a project file overrides. The tests are pinned to the
oldest TUnit version that has every fix they cover. An older minimum skips them: a fix that version does not have yet is
not a regression, and the assertions-ci release of that time checked it.

Usage: tunit_contract.py <the packed adapter .nupkg> <TUnitContract.csproj>
Environment:
  GITHUB_OUTPUT  optional, receives version=<TUnit minimum of the adapter> and run=<true|false>
Exit code 1 when a file does not give exactly one TUnit version.
"""

from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET
import zipfile

from dependency_minimums import read_packed, version_key


def is_tunit(package_id: str) -> bool:
    return package_id.split(".")[0] == "TUnit"


def tunit_minimum(nupkg_path: str) -> str:
    """The one minimum version that the package declares for every TUnit dependency, in every target framework."""
    declared = read_packed(nupkg_path).minimums
    minimums = {version for (_, dependency), version in declared.items() if is_tunit(dependency)}
    if len(minimums) != 1 or None in minimums:
        found = ", ".join(sorted(str(version) for version in minimums)) or "none"
        raise ValueError(f"{nupkg_path}: expected one minimum version for all TUnit dependencies, found {found}")
    return minimums.pop()


def tunit_version(path: str, element: str) -> str:
    """The one version that every TUnit package has in <element Include="TUnit..." Version="..." />."""
    versions = {node.get("Version") for node in ET.parse(path).getroot().iter(element)
                if is_tunit(node.get("Include") or "")}
    if len(versions) != 1 or None in versions:
        found = ", ".join(sorted(str(version) for version in versions)) or "none"
        raise ValueError(f"{path}: expected one version for all TUnit packages, found {found}")
    return versions.pop()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("::error::usage: tunit_contract.py <adapter .nupkg> <TUnitContract.csproj>")
        return 1
    try:
        package, pinned = tunit_minimum(argv[0]), tunit_version(argv[1], "PackageReference")
        run = version_key(package) >= version_key(pinned)
    except (OSError, ET.ParseError, ValueError, zipfile.BadZipFile) as error:
        print(f"::error::{error}")
        return 1
    if run:
        print(f"The TUnit contract tests run on TUnit {package}.")
    else:
        print(f"::notice::The TUnit contract tests need TUnit {pinned}; the package requires {package}, "
              "so they are skipped.")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"version={package}\nrun={'true' if run else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
