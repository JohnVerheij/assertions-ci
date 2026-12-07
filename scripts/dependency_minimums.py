"""Release gate for dependency minimums.

Compares the dependency minimums of each packed package with those of its last published version on nuget.org. A
raised minimum reaches every consumer, so the CHANGELOG section of the version must say so: for each raised dependency,
one line of the section names the dependency in code formatting and gives its new minimum, for example

  - **`TUnit.Assertions`** and **`TUnit.Core`** minimum versions raised from 1.85.0 to 1.90.2.

Only a target framework the published version also has is compared. The check is enforced (exit code 1 when a line is
missing) for a version that is not on nuget.org yet, on a release build and on any build whose CHANGELOG.md has a
section for the version: a release pull request. Anywhere else, such as a dependency update after a release, a raised
minimum is a notice that names the line the next release needs, so the update still merges. The adapter's dependency
on its own core package (same version, lockstep) is not checked.

Environment:
  PACKAGE         package name without the .TUnit suffix, for example LogAssertions
  RELEASE         'true' on a release build, otherwise 'false'
  FLAT_CONTAINER  optional, the flat container base URL (default https://api.nuget.org/v3-flatcontainer/)
Usage: dependency_minimums.py <artifacts-dir> <CHANGELOG.md>
Exit code 1 when an enforced section lacks a line, or on a release build when nuget.org cannot be read (on other builds
that is a warning).
"""

from __future__ import annotations

import glob
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from typing import Callable

from release_notes import extract

DEFAULT_FLAT_CONTAINER = "https://api.nuget.org/v3-flatcontainer/"

Fetch = Callable[[str], dict]
FetchText = Callable[[str], str]


@dataclass(frozen=True)
class Nuspec:
    id: str
    version: str
    minimums: dict[tuple[str, str], str]   # (target framework, dependency ID) -> minimum version


@dataclass(frozen=True)
class Raise:
    dependency: str
    old: str
    new: str
    frameworks: tuple[str, ...]


@dataclass(frozen=True)
class Comparison:
    package: str
    baseline: str | None   # None: no earlier version on nuget.org
    published: bool        # the packed version itself is on nuget.org
    raises: tuple[Raise, ...]


def http_fetch(url: str) -> dict:
    """GETs a JSON document; a 404 (a package with no published version) reads as an empty version list."""
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "assertions-ci"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {"versions": []}
        raise


def http_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "assertions-ci"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8-sig")


def normalize(version: str) -> str:
    """The flat container lists versions in lower case and without build metadata."""
    return version.split("+", 1)[0].lower()


def listed_versions(fetch: Fetch, flat_container: str, package_id: str) -> list[str]:
    url = f"{flat_container.rstrip('/')}/{package_id.lower()}/index.json"
    return [normalize(version) for version in fetch(url).get("versions", [])]


def version_key(version: str) -> tuple:
    """Orders NuGet versions: numeric parts (padded to four), then a release above its prereleases (SemVer 2.0)."""
    release, _, prerelease = normalize(version).partition("-")
    numbers = [int(part) for part in release.split(".")]
    numbers += [0] * (4 - len(numbers))
    if not prerelease:
        return (tuple(numbers), 1, ())
    labels = tuple((0, int(label), "") if label.isdigit() else (1, 0, label) for label in prerelease.split("."))
    return (tuple(numbers), 0, labels)


def minimum(version_range: str) -> str | None:
    """The lower bound of a NuGet version range: '1.2.0' and '[1.2.0, )' give 1.2.0, '(, 2.0]' gives None. An exclusive
    lower bound counts as its version; dotnet pack never writes one."""
    text = version_range.strip()
    if text[:1] in "[(":
        text = text[1:].split(",", 1)[0].rstrip("])").strip()
    return text or None


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_nuspec(xml: str) -> Nuspec:
    root = ET.fromstring(xml)
    metadata = next((element for element in root if local_name(element.tag) == "metadata"), None)
    fields = {} if metadata is None else {local_name(element.tag): (element.text or "").strip() for element in metadata}
    if metadata is None or not fields.get("id") or not fields.get("version"):
        raise ValueError("the .nuspec has no id or version")
    minimums: dict[tuple[str, str], str] = {}
    for dependencies in (element for element in metadata if local_name(element.tag) == "dependencies"):
        for child in dependencies:
            if local_name(child.tag) == "group":
                framework, entries = child.get("targetFramework", ""), list(child)
            else:
                framework, entries = "", [child]
            for entry in entries:
                lower = minimum(entry.get("version", ""))
                if local_name(entry.tag) == "dependency" and lower:
                    minimums[(framework, entry.get("id", ""))] = lower
    return Nuspec(fields["id"], fields["version"], minimums)


def read_packed(nupkg_path: str) -> Nuspec:
    with zipfile.ZipFile(nupkg_path) as archive:
        names = [name for name in archive.namelist() if "/" not in name and name.endswith(".nuspec")]
        if len(names) != 1:
            raise ValueError(f"{nupkg_path}: expected one .nuspec at the root, found {len(names)}")
        return parse_nuspec(archive.read(names[0]).decode("utf-8-sig"))


def baseline_version(published: list[str], version: str) -> str | None:
    """The highest published version that is not above the packed one: the version itself after its release."""
    candidates = [candidate for candidate in published if version_key(candidate) <= version_key(version)]
    return max(candidates, key=version_key, default=None)


def raises(packed: Nuspec, baseline: Nuspec, skipped: set[str]) -> list[Raise]:
    """Each dependency whose minimum rose in a target framework the baseline also has, merged across frameworks."""
    found: dict[tuple[str, str, str], set[str]] = {}
    for (framework, dependency), new in packed.minimums.items():
        old = baseline.minimums.get((framework, dependency))
        if old and dependency not in skipped and version_key(new) > version_key(old):
            found.setdefault((dependency, old, new), set()).add(framework)
    return merge([Raise(dep, old, new, tuple(sorted(fws))) for (dep, old, new), fws in found.items()])


def merge(items: list[Raise]) -> list[Raise]:
    """One entry per dependency and new minimum, across frameworks and packages: the lowest old minimum and the union
    of the frameworks. The CHANGELOG line names the new minimum, which is what a consumer must have."""
    olds: dict[tuple[str, str], str] = {}
    frameworks: dict[tuple[str, str], set[str]] = {}
    for item in items:
        key = (item.dependency, item.new)
        if key not in olds or version_key(item.old) < version_key(olds[key]):
            olds[key] = item.old
        frameworks.setdefault(key, set()).update(item.frameworks)
    return sorted(
        (Raise(dep, olds[(dep, new)], new, tuple(sorted(frameworks[(dep, new)]))) for dep, new in olds),
        key=lambda item: (item.dependency, version_key(item.new)),
    )


def suggested_lines(items: list[Raise]) -> list[str]:
    """CHANGELOG lines in the family's wording, one per (old, new) pair. A dependency raised differently per target
    framework gets one line per framework."""
    split = {item.dependency for item in items if sum(other.dependency == item.dependency for other in items) > 1}
    groups: dict[tuple[str, str, tuple[str, ...]], list[str]] = {}
    for item in items:
        where = item.frameworks if item.dependency in split else ()
        groups.setdefault((item.old, item.new, where), []).append(f"**`{item.dependency}`**")
    lines = []
    for (old, new, where), names in sorted(groups.items(), key=lambda group: (version_key(group[0][1]), group[0][2])):
        subject = " and ".join(names) + (" minimum versions" if len(names) > 1 else " minimum version")
        frameworks = " on " + " and ".join(f"`{framework}`" for framework in where) if where else ""
        lines.append(f"- {subject} raised from {old} to {new}{frameworks}.")
    return lines


def mentioned(section: str, item: Raise) -> bool:
    """A line of the section names the dependency in code formatting and gives its new minimum."""
    version = re.compile(rf"(?<![\w.]){re.escape(item.new)}(?![\w-]|\.\d)")
    return any(f"`{item.dependency}`" in line and version.search(line) for line in section.splitlines())


def compare(packed: Nuspec, skipped: set[str], fetch, fetch_text: FetchText, flat_container: str) -> Comparison:
    published = listed_versions(fetch, flat_container, packed.id)
    baseline = baseline_version(published, packed.version)
    is_published = normalize(packed.version) in published
    if baseline is None:
        return Comparison(packed.id, None, is_published, ())
    lower = packed.id.lower()
    nuspec = parse_nuspec(fetch_text(f"{flat_container.rstrip('/')}/{lower}/{baseline}/{lower}.nuspec"))
    return Comparison(packed.id, baseline, is_published, tuple(raises(packed, nuspec, skipped)))


def report(comparisons: list[Comparison], version: str, changelog: str, release: bool) -> bool:
    """Prints the result; returns False when the check is enforced and a line is missing."""
    for comparison in comparisons:
        if comparison.baseline is None:
            print(f"{comparison.package} {version}: no earlier version on nuget.org, nothing to compare")
        elif not comparison.raises:
            print(f"{comparison.package} {version}: no dependency minimum raised since {comparison.baseline}")
    found = merge([item for comparison in comparisons for item in comparison.raises])
    if not found:
        return True
    try:
        section: str | None = extract(changelog, version)
    except ValueError:
        section = None
    # A version already on nuget.org is never enforced, also not by a dry-run release of main after the release: its
    # section is published, so the notice names the next release.
    enforced = not all(comparison.published for comparison in comparisons) and (release or section is not None)
    missing = [item for item in found if section is None or not mentioned(section, item)]
    for item in found:
        state = "missing from" if item in missing else "named in"
        frameworks = ", ".join(item.frameworks) or "all frameworks"
        print(f"{item.dependency}: minimum raised from {item.old} to {item.new} ({frameworks}; {state} the CHANGELOG)")
    if not missing:
        return True
    baselines = ", ".join(sorted({c.baseline for c in comparisons if c.raises and c.baseline}, key=version_key))
    where = f"the CHANGELOG section of {version}" if enforced else "the CHANGELOG section of the next release"
    message = f"Dependency minimums raised since {baselines} that {where} does not name. Add:%0A" + "%0A".join(
        suggested_lines(missing)
    )
    print(f"::{'error' if enforced else 'notice'}::{message}")
    return not enforced


def main(argv: list[str], env: dict[str, str], fetch=http_fetch, fetch_text: FetchText = http_text) -> int:
    if len(argv) != 3:
        print("usage: dependency_minimums.py <artifacts-dir> <CHANGELOG.md>")
        return 1
    _, artifacts, changelog_path = argv
    release_text = env.get("RELEASE", "false")
    if release_text not in ("true", "false"):
        print(f"::error::RELEASE must be 'true' or 'false', got {release_text!r}")
        return 1
    release = release_text == "true"
    package = env.get("PACKAGE", "").strip()
    flat_container = env.get("FLAT_CONTAINER", "").strip() or DEFAULT_FLAT_CONTAINER
    paths = sorted(glob.glob(os.path.join(artifacts, "*.nupkg")))
    if not package or not paths:
        print(f"::error::PACKAGE is required and {artifacts} must hold the packed .nupkg files")
        return 1
    with open(changelog_path, encoding="utf-8") as handle:
        changelog = handle.read()
    packed = [read_packed(path) for path in paths]
    try:
        comparisons = [compare(nuspec, {package}, fetch, fetch_text, flat_container) for nuspec in packed]
    except (OSError, ValueError, ET.ParseError, http.client.HTTPException) as error:
        level = "error" if release else "warning"
        print(f"::{level}::Could not compare the dependency minimums with nuget.org: {error}")
        return 1 if release else 0
    return 0 if report(comparisons, packed[0].version, changelog, release) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv, dict(os.environ)))
