"""Version gate for a package release.

The packages of a repository ship in lockstep: every csproj file must declare the same <Version>, and a release must run on
the tag v<that version>. A dry-run has no tag; it only checks that the csproj files agree.

Environment:
  PACKAGES       the names of the packages with spaces between them, for example LogAssertions LogAssertions.TUnit
  DRY_RUN        'true' for a dry-run (no tag needed), otherwise 'false'
  GITHUB_REF     the triggering ref; must be refs/tags/v<version> unless DRY_RUN is 'true'
  GITHUB_OUTPUT  optional, receives version=<version> and prerelease=<true|false>
Exit code 1 when the versions disagree or the ref is not a release tag.
"""

from __future__ import annotations

import os
import re
import sys
import xml.etree.ElementTree as ET

SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
TAG_PREFIX = "refs/tags/v"


def parse_flag(name: str, value: str) -> bool:
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be 'true' or 'false', got {value!r}")
    return value == "true"


def declared_versions(csproj_path: str) -> list[str]:
    """The <Version> properties of a project file in any <PropertyGroup>, also one in a <Choose>, with or without the XML
    namespace of MSBuild. An empty one counts, as an empty text: after another one it takes that version away, and the
    package gets 1.0.0. The <Version> of a package reference is no property of the project."""
    root = ET.parse(csproj_path).getroot()
    return [(prop.text or "").strip() for group in root.findall(".//{*}PropertyGroup") for prop in group.findall("{*}Version")]


def read_version(csproj_path: str) -> str:
    versions = declared_versions(csproj_path)
    if len(versions) != 1:
        raise ValueError(f"{csproj_path}: expected exactly one <Version>, found {len(versions)}")
    if not versions[0]:
        raise ValueError(f"{csproj_path}: the <Version> is empty")
    return versions[0]


def tag_version(ref: str) -> str:
    if not ref.startswith(TAG_PREFIX):
        raise ValueError(f"A release must run on a v<version> tag, got ref {ref!r}")
    return ref[len(TAG_PREFIX):]


def package_names(value: str) -> list[str]:
    """The names in the value of PACKAGES; at least one."""
    names = value.split()
    if not names:
        raise ValueError("PACKAGES names no package")
    return names


def resolve(packages: list[str], dry_run: bool, ref: str, root: str = ".") -> str:
    paths = [os.path.join(root, "src", package, f"{package}.csproj") for package in packages]
    declared = {path: read_version(path) for path in paths}
    # A dry-run releases what the csproj files declare, which is the same version in each.
    expected = declared[paths[-1]] if dry_run else tag_version(ref)
    if not SEMVER.match(expected):
        raise ValueError(f"Version {expected!r} is not a semantic version")
    mismatches = [f"{path} declares {version}" for path, version in declared.items() if version != expected]
    if mismatches:
        raise ValueError(f"Version mismatch, expected {expected}: " + "; ".join(mismatches))
    return expected


def main() -> int:
    try:
        packages = package_names(os.environ["PACKAGES"])
        dry_run = parse_flag("DRY_RUN", os.environ.get("DRY_RUN", "false"))
        version = resolve(packages, dry_run, os.environ.get("GITHUB_REF", ""))
    except (KeyError, OSError, ValueError, ET.ParseError) as error:
        print(f"::error::{error}")
        return 1

    prerelease = "true" if "-" in version else "false"
    print(f"Version {version} (prerelease: {prerelease}, dry-run: {str(dry_run).lower()})")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"version={version}\nprerelease={prerelease}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
