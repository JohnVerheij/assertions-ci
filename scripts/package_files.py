#!/usr/bin/env python3
"""Files a consumer needs from the packed packages and no unit test sees, such as build/*.targets or an analyzer.

Usage: package_files.py <package.nupkg>...

EXPECTED_FILES names the files, one path per line. Each must be in one of the packages: an analyzer can be in the core
package or in the adapter, as a project that references only the adapter gets the analyzers of both, also when its
dependency on the core package has exclude="Build,Analyzers". NuGet imports build/<package>.props and
build/<package>.targets (also from buildTransitive/ and buildMultiTargeting/) only from the package of that name, so for a
file named after one of the packages only that package counts. Exit 1 when a file is missing, with the files of each
package.
"""
import os
import re
import sys
import zipfile

# NuGet still reads buildCrossTargeting, the first name of buildMultiTargeting.
BUILD_FILE_RE = re.compile(r"build(?:Transitive|MultiTargeting|CrossTargeting)?/(?:[^/]+/)?(?P<package>[^/]+)\.(?:props|targets)")
NUSPEC_RE = re.compile(r"(?P<package>[^/]+)\.nuspec")


def package_id(files: list[str]) -> str:
    """The ID of a package: the name of its .nuspec."""
    return next(found["package"] for found in map(NUSPEC_RE.fullmatch, files) if found)


def missing(expected: list[str], packages: dict[str, list[str]]) -> list[str]:
    """A line for each expected file that is in none of the packages (their files by ID), or only in one NuGet does not
    import it from."""
    out = []
    for path in expected:
        holders = [package for package, files in packages.items() if path in files]
        build_file = BUILD_FILE_RE.fullmatch(path)
        owner = build_file["package"] if build_file and build_file["package"] in packages else None
        if not holders:
            out.append(f"{path} is in none of the packages")
        elif owner and owner not in holders:
            out.append(f"{path} is in {', '.join(holders)}; NuGet imports it only from {owner}")
    return out


def main(argv: list[str]) -> int:
    expected = [line.strip() for line in os.environ.get("EXPECTED_FILES", "").splitlines() if line.strip()]
    if len(argv) < 2 or not expected:
        print("usage: EXPECTED_FILES=<paths> package_files.py <package.nupkg>...")
        return 2
    packages = {}
    for path in argv[1:]:
        with zipfile.ZipFile(path) as package:
            files = package.namelist()
        packages[package_id(files)] = files
    issues = missing(expected, packages)
    if not issues:
        print(f"OK  {len(expected)} expected file(s) in {', '.join(packages)}")
        return 0
    for issue in issues:
        print(f"::error::{issue}")
    for package, files in packages.items():
        print(f"{package}:")
        for name in files:
            print(f"  {name}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
