"""Release gate for dependency minimums.

Compares the dependency minimums of each packed package with those of its baseline, the highest version on nuget.org
that is not above the packed one: the version before it, or the version itself once it is published. Only a preview is
compared with a preview; a release names every minimum raised since the release before it. A raised minimum
reaches every consumer, so the CHANGELOG section of the version must say so: for each raised dependency, one entry of
the section (a paragraph, also one wrapped over several lines, such as a list item; a heading; or a table row) names
the dependency in code formatting and gives its new minimum, not as the old one after "from", for example

  - **`TUnit.Assertions`** and **`TUnit.Core`** minimum versions raised from 1.85.0 to 1.90.2.

Entries are read as cmark reads the section (markdown_fences.scan), with GitHub's tables; HTML comments and code do
not count. A version in an entry also counts with a zero fourth part written or left out, which NuGet reads as equal,
as 1.90.2.0 for 1.90.2. The section is the one whose heading NuGet reads as the version, as [0.9.0] or [0.9] for a
packed 0.9.0.0, so no release pull request goes unenforced for the way its heading writes the version.

Only a target framework the published version also has is compared. A dependency the published version did not have
is new, not raised; one it had without a lower bound had no minimum, so a lower bound added later is a raise. The check
is enforced (exit code 1 when an entry is missing) for a raise in a package version that is not on nuget.org yet, on a
release build and on any build whose CHANGELOG.md has a heading for the version, also one with nothing under it: a
release pull request; on other builds it is a notice. A package version that is already on nuget.org, after its release
or as one package of a partly published release, is compared with itself as published, so a dependency update since
then is a notice. A notice names the entry the next release needs, so the update still merges, and that entry under
[Unreleased] answers it. The adapter's dependency on its own core package (same version, lockstep) is not checked.

Environment:
  PACKAGE         package name without the .TUnit suffix, for example LogAssertions
  RELEASE         'true' on a release build, otherwise 'false'
  FLAT_CONTAINER  optional, the flat container base URL (default https://api.nuget.org/v3-flatcontainer/)
Usage: dependency_minimums.py <artifacts-dir> <CHANGELOG.md>
Exit code 1 on wrong usage, when the CHANGELOG or a packed package cannot be read (also a packed version or dependency
minimum that is not a version), when the packed packages differ in version, when an enforced raise has no entry, and on
a release build when the comparison with nuget.org fails, for example when nuget.org cannot be read (on other builds
that is a warning).
"""

from __future__ import annotations

import glob
import http.client
import json
import lzma
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass
from typing import Callable

import markdown_fences
from release_notes import extract

DEFAULT_FLAT_CONTAINER = "https://api.nuget.org/v3-flatcontainer/"
# "from" right before a version, also formatted or linked, as in **from**, _from_ (an underscore is a word character
# for \b) or from [1.0.0](link).
AFTER_FROM = re.compile(r"(?<![^\W_])from[\s`*_\[]*$", re.IGNORECASE)
CHANGELOG_HEADING = re.compile(r"^## \[([^\]\n]*)\]", re.MULTILINE)
# The block quote markers at the start of a line.
QUOTE_MARKERS = re.compile(r"^[ \t]*(?:>[ \t]?)+")
# The list item markers at the start of a line ('- ', '1. ', also nested as in '- 1. ').
LIST_MARKERS = re.compile(r"^(?:(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)+")
# The delimiter row of a GitHub table ('| --- | :-: |'), under a header row with as many cells.
TABLE_DELIMITER = re.compile(r"\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
# A NuGet version: up to four numeric parts, then optionally a prerelease and build metadata.
NUGET_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){0,3}(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z.-]+)?")

Fetch = Callable[[str], dict]
FetchText = Callable[[str], str]


@dataclass(frozen=True)
class Nuspec:
    id: str
    version: str
    minimums: dict[tuple[str, str], str | None]   # (target framework, dependency ID) -> minimum version, None: none


@dataclass(frozen=True)
class Raise:
    dependency: str
    old: str | None   # None: the published version had no minimum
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
    """GETs a text document, such as a .nuspec."""
    request = urllib.request.Request(url, headers={"User-Agent": "assertions-ci"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8-sig")


def normalize(version: str) -> str:
    """The flat container lists versions in lower case and without build metadata."""
    return version.split("+", 1)[0].lower()


def listed_versions(fetch: Fetch, flat_container: str, package_id: str) -> list[str]:
    """The versions of the package on nuget.org; a ValueError when the response is not a list of versions."""
    url = f"{flat_container.rstrip('/')}/{package_id.lower()}/index.json"
    data = fetch(url)
    versions = data.get("versions", []) if isinstance(data, dict) else None
    if not isinstance(versions, list) or not all(isinstance(version, str) for version in versions):
        raise ValueError(f"{url} did not return a list of versions")
    return [normalize(version) for version in versions]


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
    lower bound counts as its version."""
    text = version_range.strip()
    if text.startswith(("[", "(")):
        text = text[1:].split(",", 1)[0].rstrip("])").strip()
    return text or None


def local_name(tag: str) -> str:
    """An XML tag without its namespace."""
    return tag.rsplit("}", 1)[-1]


def parse_nuspec(xml: str) -> Nuspec:
    """The ID, version and dependency minimums of a .nuspec, with or without the nuspec namespace."""
    root = ET.fromstring(xml)
    metadata = next((element for element in root if local_name(element.tag) == "metadata"), None)
    fields = {} if metadata is None else {local_name(element.tag): (element.text or "").strip() for element in metadata}
    if metadata is None or not fields.get("id") or not fields.get("version"):
        raise ValueError("the .nuspec has no id or version")
    minimums: dict[tuple[str, str], str | None] = {}
    for dependencies in (element for element in metadata if local_name(element.tag) == "dependencies"):
        for child in dependencies:
            if local_name(child.tag) == "group":
                framework, entries = child.get("targetFramework", ""), list(child)
            else:
                framework, entries = "", [child]
            for entry in entries:
                if local_name(entry.tag) == "dependency":
                    minimums[(framework, entry.get("id", ""))] = minimum(entry.get("version", ""))
    return Nuspec(fields["id"], fields["version"], minimums)


def read_packed(nupkg_path: str) -> Nuspec:
    """The .nuspec at the root of a packed package; a ValueError when its version or a dependency minimum is not a
    version."""
    with zipfile.ZipFile(nupkg_path) as archive:
        names = [name for name in archive.namelist() if "/" not in name and name.endswith(".nuspec")]
        if len(names) != 1:
            raise ValueError(f"{nupkg_path}: expected one .nuspec at the root, found {len(names)}")
        nuspec = parse_nuspec(archive.read(names[0]).decode("utf-8-sig"))
    for version in (nuspec.version, *nuspec.minimums.values()):
        if not NUGET_VERSION.fullmatch(version or "0"):
            raise ValueError(f"{nupkg_path}: {version!r} is not a version")
    return nuspec


def baseline_version(published: list[str], version: str) -> str | None:
    """The highest published version that is not above the packed one: the version itself after its release. A release is
    never compared with a preview: its CHANGELOG section is for a consumer that comes from the release before it."""
    preview = "-" in normalize(version)
    candidates = [candidate for candidate in published
                  if version_key(candidate) <= version_key(version) and (preview or "-" not in normalize(candidate))]
    return max(candidates, key=version_key, default=None)


def raises(packed: Nuspec, baseline: Nuspec, skipped: set[str]) -> list[Raise]:
    """Each dependency whose minimum rose in a target framework the baseline also has, merged across frameworks. A
    dependency the baseline did not have is new, not raised. NuGet IDs and frameworks match without regard to case."""
    olds = {(framework.lower(), dependency.lower()): old for (framework, dependency), old in baseline.minimums.items()}
    skip = {name.lower() for name in skipped}
    found: dict[tuple[str, str | None, str], set[str]] = {}
    for (framework, dependency), new in packed.minimums.items():
        key = (framework.lower(), dependency.lower())
        if new is None or key[1] in skip or key not in olds:
            continue
        old = olds[key]
        if old is None or version_key(new) > version_key(old):
            found.setdefault((dependency, old, new), set()).add(framework)
    return merge([Raise(dep, old, new, tuple(sorted(fws))) for (dep, old, new), fws in found.items()])


def identity(item: Raise) -> tuple[str, tuple]:
    """A raise by dependency ID, without regard to case, and new minimum, with equal versions such as 1.90.2 and
    1.90.2.0 as one."""
    return (item.dependency.lower(), version_key(item.new))


def floor_key(version: str | None) -> tuple:
    """Orders old minimums, with no minimum (None) below every version."""
    return () if version is None else (version_key(version),)


def merge(items: list[Raise]) -> list[Raise]:
    """One entry per dependency and new minimum, across frameworks and packages: the lowest old minimum and the union
    of the frameworks. The CHANGELOG entry names the new minimum, which is what a consumer must have."""
    firsts: dict[tuple[str, tuple], Raise] = {}
    olds: dict[tuple[str, tuple], str | None] = {}
    frameworks: dict[tuple[str, tuple], set[str]] = {}
    for item in items:
        key = identity(item)
        if key not in firsts:
            firsts[key], olds[key] = item, item.old
        elif floor_key(item.old) < floor_key(olds[key]):
            olds[key] = item.old
        frameworks.setdefault(key, set()).update(item.frameworks)
    merged = [
        Raise(first.dependency, olds[key], first.new, tuple(sorted(frameworks[key]))) for key, first in firsts.items()
    ]
    return sorted(merged, key=lambda raised: (raised.dependency.lower(), version_key(raised.new)))


def suggested_lines(items: list[Raise], every: list[Raise] | None = None) -> list[str]:
    """CHANGELOG lines in the family's wording, one per (old, new) pair. A dependency raised differently per target
    framework, among every raise found (by default the items), gets one line per framework, also when the CHANGELOG
    already names the raise of another framework."""
    pool = items if every is None else every
    ids = [item.dependency.lower() for item in pool]
    split = {dependency for dependency in ids if ids.count(dependency) > 1}
    groups: dict[tuple[str | None, str, tuple[str, ...]], list[str]] = {}
    for item in items:
        where = item.frameworks if item.dependency.lower() in split else ()
        groups.setdefault((item.old, item.new, where), []).append(f"**`{item.dependency}`**")
    lines = []
    for (old, new, where), names in sorted(groups.items(), key=lambda group: (version_key(group[0][1]), group[0][2])):
        subject = " and ".join(names) + (" minimum versions" if len(names) > 1 else " minimum version")
        frameworks = " on " + " and ".join(f"`{framework}`" for framework in where) if where else ""
        change = f"raised from {old} to {new}{frameworks}" if old else f"set to {new}{frameworks} (no minimum before)"
        lines.append(f"- {subject} {change}.")
    return lines


def cells(row: str) -> int:
    """The number of cells of a GitHub table row: the parts between pipes that no backslash escapes, without a pipe at
    the start or end of the row."""
    return len(re.split(r"(?<!\\)\|", row.removeprefix("|").removesuffix("|")))


def header_row(text: str, kind: str) -> str:
    """The header row of a table, without its list item markers when its line started a block (a list item); a line that
    continues a paragraph, such as '2. | a |' under it, keeps them, since cmark reads them as text there."""
    return LIST_MARKERS.sub("", text) if kind == markdown_fences.TEXT else text


def entries(section: str) -> list[str]:
    """The entries of a section: paragraphs (also list items), each wrapped over several lines joined into one, headings
    and the rows of GitHub tables, as cmark reads them (markdown_fences.scan), without block quote markers and HTML
    comments. A setext heading underline or a thematic break ends an entry; HTML blocks and code are no entries."""
    lines = markdown_fences.lines_of(section)
    found: list[list[str]] = []
    table = False
    previous = markdown_fences.BLANK
    for line, kind in zip(lines, markdown_fences.scan(lines).kinds):
        text = QUOTE_MARKERS.sub("", line).strip()
        delimiter = kind == markdown_fences.CONTINUED and not table and "|" in text and TABLE_DELIMITER.match(text)
        if delimiter and cells(text) == cells(header_row(found[-1][-1], previous)):
            # A table interrupts the paragraph: its line before is the header row (in a list item, after the marker),
            # and each row after is an entry.
            table = True
            found.append([found[-1].pop()])
        elif kind == markdown_fences.CONTINUED and not table:
            found[-1].append(text)
        elif kind in (markdown_fences.TEXT, markdown_fences.CONTINUED):
            table = table and kind == markdown_fences.CONTINUED
            found.append([text])
        previous = kind
    joined = (re.sub(r"<!--.*?-->", "", " ".join(entry)) for entry in found)
    return [entry for entry in joined if entry]


def version_pattern(version: str) -> re.Pattern[str]:
    """The version in text, not as part of a longer version or word (any case; an underscore around it, as in _1.90.2_,
    is emphasis, but one inside a word, as in 1.90.2_1, is not), also in the forms NuGet reads as equal: zero parts
    added up to four, and a zero fourth part left out, so 1.90.2 and 1.90.2.0 are one version. A third part is never
    left out: 10.0 reads as a .NET version, not as 10.0.0."""
    release, dash, prerelease = normalize(version).partition("-")
    parts = release.split(".")
    if len(parts) == 4 and int(parts[3]) == 0:
        parts.pop()
    zeros = 4 - len(parts)
    text = r"\.".join(re.escape(part) for part in parts) + rf"(?:\.0){{0,{zeros}}}" + re.escape(dash + prerelease)
    before = r"(?<![^\W_])(?<![^\W_]_)(?<!\.)"
    after = r"(?![^\W_]|-|\.[^\W_]|\.-|\._|_[^\W_])"
    return re.compile(before + text + after, re.IGNORECASE)


def mentioned(section: str, item: Raise) -> bool:
    """An entry of the section names the dependency in code formatting and gives its new minimum, not as the old one
    after "from" (any case)."""
    version = version_pattern(item.new)
    name = f"`{item.dependency}`".lower()
    for entry in entries(section):
        if name in entry.lower():
            for match in version.finditer(entry):
                if not AFTER_FROM.search(entry[: match.start()]):
                    return True
    return False


def compare(packed: Nuspec, skipped: set[str], fetch: Fetch, fetch_text: FetchText, flat_container: str) -> Comparison:
    """Compares a packed package with its baseline on nuget.org."""
    published = listed_versions(fetch, flat_container, packed.id)
    baseline = baseline_version(published, packed.version)
    is_published = any(version_key(version) == version_key(packed.version) for version in published)
    if baseline is None:
        return Comparison(packed.id, None, is_published, ())
    lower = packed.id.lower()
    nuspec = parse_nuspec(fetch_text(f"{flat_container.rstrip('/')}/{lower}/{baseline}/{lower}.nuspec"))
    return Comparison(packed.id, baseline, is_published, tuple(raises(packed, nuspec, skipped)))


def heading_version(changelog: str, version: str) -> str:
    """The version as a heading of the CHANGELOG writes it, by the comparison of the lockstep check (version_key), such
    as 0.9.0 or 0.9 for a packed 0.9.0.0; without such a heading, the version without its build metadata. This is
    broader than version_pattern on purpose: a heading missed here would leave a release pull request unenforced."""
    for match in CHANGELOG_HEADING.finditer(changelog):
        try:
            if version_key(match.group(1)) == version_key(version):
                return match.group(1)
        except ValueError:
            continue   # not a version, such as [Unreleased]
    return version.split("+", 1)[0]


def changelog_section(changelog: str, version: str) -> str | None:
    """The CHANGELOG section of the version; an empty string for a heading with nothing under it, None without one."""
    try:
        return extract(changelog, version)
    except ValueError:
        heading = f"## [{version}]"
        return "" if any(line.startswith(heading) for line in changelog.splitlines()) else None


def advice(comparisons: list[Comparison], items: list[Raise], where: str, every: list[Raise]) -> str:
    """The message for raised minimums that the CHANGELOG does not name, with the lines to add."""
    keys = {identity(item) for item in items}
    baselines = {c.baseline for c in comparisons if c.baseline and any(identity(r) in keys for r in c.raises)}
    return (
        f"Dependency minimums raised since {', '.join(sorted(baselines, key=version_key))} that {where} does not name."
        " Add:\n" + "\n".join(suggested_lines(items, every))
    )


def report(comparisons: list[Comparison], version: str, changelog: str, release: bool) -> bool:
    """Prints the result; returns False when an enforced raise has no line."""
    for comparison in comparisons:
        if comparison.baseline is None:
            print(f"{comparison.package} {version}: no earlier version on nuget.org, nothing to compare")
        elif not comparison.raises:
            print(f"{comparison.package} {version}: no dependency minimum raised since {comparison.baseline}")
    found = merge([item for comparison in comparisons for item in comparison.raises])
    if not found:
        return True
    section = changelog_section(changelog, version)
    unreleased = changelog_section(changelog, "Unreleased") or ""
    # Only a raise in a package version that is not on nuget.org yet is enforced, by the section of the version. A
    # package version already there, such as the version itself after its release or one package of a partly published
    # release, keeps its published notes, so the notice asks for a line under [Unreleased], and that line answers it.
    # An error names the raise as the unpublished packages have it, with their own old minimum.
    pending = [comparison for comparison in comparisons if not comparison.published]
    pending_raises = {identity(item): item for item in merge([raised for c in pending for raised in c.raises])}
    enforced = release or section is not None
    errors: list[Raise] = []
    notices: list[Raise] = []
    for found_item in found:
        item = found_item
        if section is not None and mentioned(section, item):
            state = "named in the CHANGELOG"
        elif enforced and identity(item) in pending_raises:
            item = pending_raises[identity(item)]
            state = "missing from the CHANGELOG"
            errors.append(item)
        elif mentioned(unreleased, item):
            state = "named under [Unreleased]"
        else:
            state = "missing from the CHANGELOG"
            notices.append(item)
        frameworks = ", ".join(item.frameworks) or "all frameworks"
        change = f"raised from {item.old} to {item.new}" if item.old else f"set to {item.new}, none before"
        print(f"{item.dependency}: minimum {change} ({frameworks}; {state})")
    if errors:
        print(f"::error::{escape(advice(pending, errors, f'the CHANGELOG section of {version}', found))}")
    if notices:
        print(f"::notice::{escape(advice(comparisons, notices, 'the [Unreleased] section of the CHANGELOG', found))}")
    return not errors


def escape(text: str) -> str:
    """Escapes text for the message of a workflow command, as the Actions toolkit does."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(argv: list[str], env: dict[str, str], fetch: Fetch = http_fetch, fetch_text: FetchText = http_text) -> int:
    """Runs the gate; returns the exit code."""
    if len(argv) != 3:
        print("usage: dependency_minimums.py <artifacts-dir> <CHANGELOG.md>")
        return 1
    _, artifacts, changelog_path = argv
    release_text = env.get("RELEASE", "false")
    if release_text not in ("true", "false"):
        print(f"::error::RELEASE must be 'true' or 'false', got {escape(repr(release_text))}")
        return 1
    release = release_text == "true"
    package = env.get("PACKAGE", "").strip()
    flat_container = env.get("FLAT_CONTAINER", "").strip() or DEFAULT_FLAT_CONTAINER
    paths = sorted(glob.glob(os.path.join(artifacts, "*.nupkg")))
    if not package or not paths:
        print(f"::error::PACKAGE is required and {escape(artifacts)} must hold the packed .nupkg files")
        return 1
    try:
        with open(changelog_path, encoding="utf-8") as handle:
            changelog = handle.read()
        packed = [read_packed(path) for path in paths]
        # A broken archive can also fail in zlib or lzma or end early; an encrypted one raises RuntimeError.
        versions = {version_key(nuspec.version): normalize(nuspec.version) for nuspec in packed}
    except (
        OSError, ValueError, zipfile.BadZipFile, ET.ParseError, zlib.error, lzma.LZMAError, EOFError, RuntimeError
    ) as error:
        print(f"::error::Could not read the CHANGELOG or a packed package: {escape(str(error))}")
        return 1
    if len(versions) > 1:
        listed = ", ".join(sorted(versions.values(), key=version_key))
        print(f"::error::The packed packages differ in version ({escape(listed)}); they release in lockstep")
        return 1
    try:
        comparisons = [compare(nuspec, {package}, fetch, fetch_text, flat_container) for nuspec in packed]
    except (OSError, ValueError, ET.ParseError, http.client.HTTPException) as error:
        level = "error" if release else "warning"
        print(f"::{level}::Could not compare the dependency minimums: {escape(str(error))}")
        return 1 if release else 0
    version = heading_version(changelog, packed[0].version)
    return 0 if report(comparisons, version, changelog, release) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv, dict(os.environ)))
