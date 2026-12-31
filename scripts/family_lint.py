#!/usr/bin/env python3
"""Family lint gate for a package repository (CI-safe: no sensitive terms).

Usage: family_lint.py [<repo root>]  (default: the current directory)

Checks, each exit 1 on a violation:
- CHANGELOG.md follows Keep a Changelog and the family conventions; its [unreleased] link compares from the newest
  version in the file;
- every src/**/*.csproj has the same <Version>, in the form 1.2.0 or 1.2.0-preview.1, and CHANGELOG.md has no newer one;
- src/ has a project of a package;
- ci.yml and release.yml give package-ci.yml the same inputs, except release, and the inputs that say what the repository has
  (package, has-core, adapters, test-frameworks) name its projects, also those of package-publish;
- every src/**/*.csproj <PackageTags> follows the two-variant order;
- American English: no known British spellings in tracked text files (a word list; release history and snapshot
  baselines excepted);
- README facts: the minimum of a test framework in every README equals its central version, which a test framework with a
  package must have, the TUnit adapter's README names every sibling package, and the first row of the SECURITY.md supported-versions table is the current version line (for a
  preview, the line of the latest release);
- target frameworks: every project lists the target frameworks of the TUnit adapter, or of the core without one (a Roslyn
  component targets netstandard2.0 instead), and the .NET badge and the requirements line of every README name exactly those .NET
  versions;
- the shared files match the family templates (family_sync.py check: templates/package/, obsolete files, local tools).
"""
import glob
import itertools
import os
import re
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterable
from typing import NamedTuple

# The sibling module family_sync, also when Python runs isolated (-I), which leaves the script's folder off sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import family_sync
import release_version

ALLOWED_H3 = {"Added", "Changed", "Deprecated", "Removed", "Fixed", "Security", "BREAKING"}
ORDER = ["Added", "Changed", "Deprecated", "Removed", "Fixed", "Security"]
# A release, or a preview of one: 0.12.0, or 0.12.0-preview.1 for the versions consumers try before it.
VERSION = r"\d+\.\d+\.\d+(?:-preview\.[1-9]\d*)?"
VER_RE = re.compile(rf"^## \[({VERSION})\] - \d{{4}}-\d{{2}}-\d{{2}}: \S.*$")
PACKAGE_CI_RE = re.compile(r" *uses: +JohnVerheij/assertions-ci/\.github/workflows/package-ci\.yml@")
PACKAGE_CI = "package-ci.yml"
PACKAGE_PUBLISH = "package-publish"
# The step of a release that publishes; its key can follow the - of the step.
PUBLISH_RE = re.compile(r" *(?:- +)?uses: +JohnVerheij/assertions-ci/\.github/actions/package-publish@")
JOB_RE = re.compile(r" *[\w-]+:(?: +#.*)?$")
# A line of a job at the depth of its keys: a key, or an item of a list.
JOB_KEY_RE = re.compile(r" *(?:(?P<name>[a-z-]+):(?: |$)|- )")
WITH_RE = re.compile(r" *with:(?: +#.*)?$")
# An input of a workflow call: a name, and a value on the same line, in quotes or not, or the | of a block value.
INPUT_RE = re.compile(r""" *(?P<name>[a-z0-9-]+): +(?:(?P<block>[|][+-]?)|(?P<quote>['"])(?P<quoted>[^'"#\\]*)(?P=quote)"""
                      r"""|(?P<plain>[\w./$][^'"#]*?))(?: +#.*)?$""")
# The inputs that say what a repository has, with their defaults.
LAYOUT_DEFAULTS = {"package": "", "has-core": "true", "adapters": "TUnit", "test-frameworks": ""}
# What a boolean input can be written as.
BOOLEANS = ("true", "True", "TRUE", "false", "False", "FALSE")
UNREADABLE_CALL = ("the inputs of package-ci.yml cannot be read; call it once, write the keys of its job and of with: without "
                   "quotes and each on a line of its own, a value of more lines as a | block, and no quote or # in another "
                   "value; name it elsewhere only in a comment on a line of its own")
UNREADABLE_PUBLISH = ("the inputs of package-publish cannot be read; call it once, with: below uses:, write each input on a line of "
                      "its own, a value of more lines as a | block, and no quote or # in another value; name it elsewhere only in "
                      "a comment on a line of its own")
VER_LOOSE = re.compile(rf"^## \[({VERSION})\]")
FOOT_RE = re.compile(rf"^\[({VERSION})\]:(\s*)(\S.*?)\s*$")
UNREL_FOOT_RE = re.compile(r"^\[[Uu]nreleased\]:(\s*)(\S.*?)\s*$")
TAGS_RE = re.compile(r"<PackageTags>(.*?)</PackageTags>")

def _ver(s: str) -> tuple[int, ...]:
    """The sort key of a version: a release comes after all its previews, and preview.10 after preview.9."""
    release, _, preview = s.partition("-preview.")
    return (*(int(p) for p in release.split(".")), 0 if preview else 1, int(preview or 0))

def _order_issues(header_versions: list[str]) -> list[str]:
    out = []
    for a, b in zip(header_versions, header_versions[1:]):
        if _ver(a) <= _ver(b):
            out.append(f"versions must be newest-first: [{a}] should sit above [{b}], not below")
    return out

def _footer_issues(line: str, i: int, footer_versions: list[str]) -> list[str]:
    fm = FOOT_RE.match(line)
    if fm:
        footer_versions.append(fm.group(1))
        out = []
        if fm.group(2) != " ":
            out.append(f"L{i}: footer [{fm.group(1)}] needs exactly one space after ':'")
        if not fm.group(3).rstrip().endswith(f"v{fm.group(1)}"):
            out.append(f"L{i}: footer [{fm.group(1)}] should target 'v{fm.group(1)}': {fm.group(3).strip()!r}")
        return out
    um = UNREL_FOOT_RE.match(line)
    if um:
        out = []
        if um.group(1) != " ":
            out.append(f"L{i}: footer [unreleased] needs exactly one space after ':'")
        if not um.group(2).rstrip().endswith("HEAD"):
            out.append(f"L{i}: footer [unreleased] should target 'HEAD': {um.group(2).strip()!r}")
        return out
    return []

def _header_issues(line: str, i: int, header_versions: list[str]) -> tuple[list[str], str]:
    """Validate a non-Unreleased '## [...]' header. Returns (issues, cur)."""
    m = VER_LOOSE.match(line)
    if not m:
        return [f"L{i}: malformed version header, expected '## [x.y.z] - YYYY-MM-DD: summary': {line.strip()!r}"], line.strip()
    header_versions.append(m.group(1))
    issues = []
    if not VER_RE.match(line):
        issues.append(f"L{i}: version header not '## [x.y.z] - YYYY-MM-DD: summary': {line.strip()!r}")
    return issues, m.group(1)

def _section_issues(line: str, i: int, cur: 'str | None', seen: list[int]) -> list[str]:
    """Validate a '### ' section header; records its order index in `seen`."""
    name = line[4:].strip()
    if name not in ALLOWED_H3:
        return [f"L{i}: non-standard section '### {name}'"]
    if name not in ORDER:
        return []
    idx = ORDER.index(name)
    if idx in seen:
        out = [f"L{i}: duplicate '### {name}' section under [{cur}]"]
    elif seen and idx < seen[-1]:
        out = [f"L{i}: '### {name}' out of order under [{cur}]"]
    else:
        out = []
    seen.append(idx)
    return out

def _unreleased_base_issues(lines: list[str], header_versions: list[str]) -> list[str]:
    """The [unreleased] link must compare from the newest version in the file; a release easily leaves it at the one
    before. Nothing to compare before the first version. A link that does not end in HEAD is reported by _footer_issues."""
    if not header_versions:
        return []
    expected = f"/v{max(header_versions, key=_ver)}...HEAD"
    links = [(i, m.group(2)) for i, m in enumerate(map(UNREL_FOOT_RE.match, lines), 1) if m]
    return [f"L{i}: footer [unreleased] should compare from the newest version, '{expected[1:]}': {target!r}"
            for i, target in links if target.endswith("HEAD") and not target.endswith(expected)]

def lint_changelog(path: str) -> list[str]:
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    v, header_versions, footer_versions = [], [], []
    if not any(line.strip() == "## [Unreleased]" for line in lines):
        v.append("missing '## [Unreleased]' section")
    if not any(line.strip().lower().startswith("[unreleased]:") for line in lines):
        v.append("missing '[unreleased]:' footer link")
    cur, seen, first_section, unreleased_at = None, [], None, None
    for i, line in enumerate(lines, 1):
        if line.startswith("## ["):
            seen = []  # every version section starts a fresh order scope
            if first_section is None:
                first_section = line.strip()
                if first_section != "## [Unreleased]":
                    v.append(f"L{i}: first section must be '## [Unreleased]', found {first_section!r}")
            if line.strip() == "## [Unreleased]":
                if unreleased_at is not None:
                    v.append(f"L{i}: duplicate '## [Unreleased]' section (first at L{unreleased_at})")
                unreleased_at = i
                cur = "Unreleased"
            else:
                issues, cur = _header_issues(line, i, header_versions)
                v += issues
        elif line.startswith("#### "):
            v.append(f"L{i}: sub-header deeper than '###' not allowed: {line.strip()!r}")
        elif line.startswith("### "):
            v += _section_issues(line, i, cur, seen)
        else:
            v += _footer_issues(line, i, footer_versions)
    v += _order_issues(header_versions)
    v += _unreleased_base_issues(lines, header_versions)
    for miss in sorted(set(header_versions) - set(footer_versions)):
        v.append(f"[{miss}] version section has no footer link")
    for miss in sorted(set(footer_versions) - set(header_versions)):
        v.append(f"[{miss}] footer link has no version section")
    return v

class TestFramework(NamedTuple):
    """A test framework with packages of its own: the first tag of such a package, how a README names the framework, the
    dependency whose central version is the minimum of the package, the package with that version that a test project has when it
    is another one, and the MSBuild SDK with that version, when it has one."""
    tag: str
    title: str
    dependency: str
    test_dependency: str = ""
    sdk: str = ""


# By the name in the name of the package, as in the input adapters of package-ci.yml.
TEST_FRAMEWORKS = {
    "TUnit": TestFramework("tunit", "TUnit", "TUnit"),
    "MSTest": TestFramework("mstest", "MSTest", "MSTest.TestFramework", "MSTest", "MSTest.Sdk"),
    "NUnit": TestFramework("nunit", "NUnit", "NUnit"),
    "Xunit": TestFramework("xunit", "xUnit.net v3", "xunit.v3.extensibility.core", "xunit.v3"),
    "Xunit.Aot": TestFramework("xunit", "xUnit.net v3", "xunit.v3.extensibility.core.aot", "xunit.v3.aot"),
}

def lint_tags(csproj: str) -> list[str]:
    m = TAGS_RE.search(family_sync.read_xml(csproj))
    if not m:
        return []
    tags = [t.strip() for t in m.group(1).split(";") if t.strip()]
    framework = TEST_FRAMEWORKS.get(os.path.basename(csproj).partition(".")[2].removesuffix(".csproj"))
    lead = [framework.tag, "assertions", "testing"] if framework else ["assertions", "testing"]
    v = []
    if tags[:len(lead)] != lead:
        v.append(f"{csproj}: PackageTags must start with '{';'.join(lead)}' (got '{';'.join(tags[:len(lead)])}')")
    if tags[-2:] != ["dotnet", "aot"]:
        v.append(f"{csproj}: PackageTags must end with 'dotnet;aot' (got '{';'.join(tags[-2:])}')")
    if not framework and "tunit" in tags:
        v.append(f"{csproj}: core PackageTags must not contain 'tunit'")
    return v

# The packages of the family. A new package is added here once, and every repository's adapter README must list it.
FAMILY = (
    "GrpcAssertions",
    "JsonAssertions",
    "LogAssertions",
    "MathAssertions",
    "MetricsAssertions",
    "SnapshotAssertions",
    "SseAssertions",
    "TimeAssertions",
    "TracingAssertions",
)

# Known British spellings. The -ise verbs need an -ise ending, so "organism" or "realistic" do not match, and "analyses"
# passes (it is also the American plural of "analysis"). A blocklist: it catches the spellings the family has used and
# the common -ise verbs, not every British word.
BRITISH_RE = re.compile(
    r"(?:initialis|recognis|normalis|serialis|organis|synchronis"  # spellchecker:disable-line
    r"|customis|optimis|utilis|prioritis|summaris|categoris)"  # spellchecker:disable-line
    r"(?:e|ed|es|ing|ation|ations|er|ers|able)\b"
    r"|analys(?:e|ed|ing|er|ers)\b"
    r"|behaviour|artefact|honour|cancelled|colour|favour|licence|centre",
    re.IGNORECASE,
)
TEXT_SUFFIXES = (".md", ".cs", ".csproj", ".props", ".targets", ".yml", ".yaml", ".json", ".xml", ".txt", ".py",
                 ".slnx", ".sh", ".ps1", ".config")
TEXT_NAMES = (".editorconfig", ".gitattributes", ".gitignore")
# Release history keeps its wording; snapshot baselines are generated; lock files and LICENSE are not ours to word.
SPELLING_SKIP = re.compile(
    r"(^|/)CHANGELOG\.md$|(^|/)LICENSE$|packages\.lock\.json$|\.(verified|received|expected)\.txt$|(^|/)Snapshots/"
    r"|(^|/)docs/_site/"
)

CENTRAL_VERSION_RE = re.compile(r'<PackageVersion\s+Include="([^"]+)"\s+Version="([^"]+)"')
# A README line that states requirements: the minimum of a test framework, the bold label anywhere, or the plain label at the
# start of a line (after a list or quote marker).
FLOOR_RE = re.compile(rf"(?<!\w)(?:{'|'.join(re.escape(framework.title) for framework in TEST_FRAMEWORKS.values())}) "
                      r"\d+\.\d+\.\d+ or later")
REQUIREMENTS_RE = re.compile(r"\*\*Requirements:\*\*|^\s*(?:[-*+>]\s+)*Requirements:")
VERSION_RE = re.compile(r"(\d+)\.(\d+)\.\d+(.*)")
VERSION_LINE_RE = re.compile(r"`(\d+\.\d+)\.x`")
# An unconditional <TargetFrameworks> or <TargetFramework> element (a conditional one has an attribute, so no match;
# commented-out elements are removed first).
FRAMEWORKS_RE = re.compile(r"<(TargetFrameworks?)>([^<]*)</\1>")
# A source generator or analyzer project: the C# compiler loads it, so it targets netstandard2.0, whatever the packages
# target.
ROSLYN_FRAMEWORKS = ["netstandard2.0"]
NET_FRAMEWORK_RE = re.compile(r"^net(\d+)\.(\d+)$")
# The shields.io badge that names the .NET versions: ![.NET](https://img.shields.io/badge/.NET-10.0%20%7C%2011.0-512BD4.svg)
NET_BADGE_RE = re.compile(r"img\.shields\.io/badge/\.NET-(.+?)-(?:[0-9A-Fa-f]{6}|[a-z]+)(?:\.svg)?(?=[)?\"'\s]|$)")
NET_MENTION_RE = re.compile(r"\.NET (\d+)\b")


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _identifier_part(line: str, start: int, word: str, code_file: bool) -> bool:
    """True when the match is part of code: a call such as GitHub's `cancelled()`, a name joined with an underscore
    (`Status_Cancelled_Fails`), or a capitalized word in camel case or after a dot (`IsCancelled`,
    `StatusCode.Cancelled`); in a C# file every capitalized match counts as code (an enum member or a status string)."""
    end = start + len(word)
    after = line[end:end + 1]
    before = line[start - 1] if start > 0 else ""
    if after in ("(", "_") or before == "_":
        return True
    if not word[0].isupper():
        return False
    return code_file or before.isalnum() or before == "."


def british_spellings(text: str, name: str) -> list[str]:
    """Known British spellings in one file's text, with their line numbers. Code is exempt (see _identifier_part), so a
    released API such as `IsCancelled` or a dependency's `StatusCode.Cancelled` passes."""
    code_file = name.endswith(".cs")
    out = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in BRITISH_RE.finditer(line):
            if not _identifier_part(line, match.start(), match.group(0), code_file):
                out.append(f"{name}:{number}: British spelling '{match.group(0)}' (use American English)")
    return out


def _tracked_files(root: str) -> list[str]:
    """The repository's tracked files, relative to root; every file below root when it is not a Git checkout."""
    try:
        result = subprocess.run(["git", "-C", root, "ls-files"], capture_output=True, text=True, check=True)
        return [line for line in result.stdout.splitlines() if line]
    except (OSError, subprocess.CalledProcessError):
        files = []
        for directory, folders, names in os.walk(root):
            folders[:] = [folder for folder in folders if folder not in (".git", ".assertions-ci")]
            for file_name in names:
                files.append(os.path.relpath(os.path.join(directory, file_name), root).replace(os.sep, "/"))
        return files


def lint_spelling(root: str, files: list[str]) -> list[str]:
    """British spellings in the tracked text files of the repository."""
    out = []
    for name in files:
        if SPELLING_SKIP.search(name):
            continue
        if not (name.endswith(TEXT_SUFFIXES) or os.path.basename(name) in TEXT_NAMES):
            continue
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        try:
            out += british_spellings(_read(path), name)
        except UnicodeDecodeError:
            continue
    return out


# The package name (without the name of a test framework), from src/<Package>.TUnit/ or src/<Package>/.
package_of = family_sync.package_name


def _readmes(root: str) -> list[str]:
    """The README of every project in src."""
    return [os.path.relpath(path, root).replace(os.sep, "/") for path in glob.glob(os.path.join(root, "src", "*", "README.md"))]


def _adapters(root: str, package: str) -> list[str]:
    """The test frameworks with a package of their own."""
    return [name[len(package) + 1:] for name in family_sync.packages(root, package) if name != package]


def _required_readmes(package: str, adapters: Iterable[str]) -> set[str]:
    """The READMEs that state the requirements: the one of the repository and the one of each adapter."""
    return {"README.md"} | {f"src/{package}.{adapter}/README.md" for adapter in adapters}


def _floor_issues(root: str, package: str) -> list[str]:
    """The minimum of a test framework in the READMEs against its central version. The README of its package and the one of the
    repository must be there and state it; any other one can."""
    props = os.path.join(root, "Directory.Packages.props")
    central = dict(CENTRAL_VERSION_RE.findall(family_sync.read_xml(props))) if os.path.isfile(props) else {}
    adapters = _adapters(root, package)
    readmes = {name: os.path.isfile(os.path.join(root, *name.split("/")))
               for name in sorted(_required_readmes(package, adapters).union(_readmes(root)))}
    out = [f"{name}: missing" for name, there in readmes.items() if not there]
    for name, framework in TEST_FRAMEWORKS.items():
        required = _required_readmes(package, [name]) if name in adapters else set()
        version = central.get(framework.dependency) or central.get(framework.test_dependency)
        if version:
            for readme in (name for name, there in readmes.items() if there):
                out += _readme_floor_issues(root, readme, framework, version, readme in required)
        elif required:
            out.append(f"Directory.Packages.props: no version of {framework.dependency}, the minimum of {package}.{name}")
    # xUnit.net has two packages with one minimum, so the README of the repository can be reported for both.
    return list(dict.fromkeys(out))


def _readme_floor_issues(root: str, name: str, framework: TestFramework, version: str, required: bool) -> list[str]:
    title, text = framework.title, _read(os.path.join(root, *name.split("/")))
    floors = re.findall(rf"(?<!\w){re.escape(title)} (\d+\.\d+\.\d+) or later", text)
    if not floors and required:
        return [f"{name}: no '{title} X.Y.Z or later' line (the {title} minimum)"]
    # A project example of an older SDK than the minimum does not restore.
    sdks = re.findall(rf'Sdk="{re.escape(framework.sdk)}/(\d+\.\d+\.\d+)"', text) if framework.sdk else []
    return [f"{name}: {title} minimum {floor} differs from the central {title} version {version}"
            for floor in floors if floor != version] + [
            f"{name}: {framework.sdk} {sdk} differs from the central {title} version {version}" for sdk in sdks if sdk != version]


def _family_issues(root: str, package: str) -> list[str]:
    path = os.path.join(root, "src", f"{package}.TUnit", "README.md")
    if not os.path.isfile(path):
        return []
    text = _read(path)
    return [f"src/{package}.TUnit/README.md: family list does not name {sibling}.TUnit"
            for sibling in FAMILY if sibling != package and f"{sibling}.TUnit" not in text]


def _changelog_versions(root: str) -> list[str]:
    """The versions with a section in CHANGELOG.md, previews included."""
    path = os.path.join(root, "CHANGELOG.md")
    found = [VER_LOOSE.match(line) for line in _read(path).splitlines()] if os.path.isfile(path) else []
    return [m.group(1) for m in found if m]


def lint_versions(root: str) -> list[str]:
    """The projects of a repository ship together, so each file under src declares the same <Version>, once, as the
    version gate of a release reads it. CHANGELOG.md can be behind it (work on the next version), but a newer version there
    means that a release forgot the project files."""
    declared: dict[str, list[str]] = {}
    issues = []
    for path in sorted(glob.glob(os.path.join(root, "src", "**", "*.csproj"), recursive=True)):
        versions = _declared_versions(path)
        if len(versions) > 1:
            issues.append(f"src: {os.path.basename(path)} has more than one <Version>: "
                          + ", ".join(version or "empty" for version in versions))
        declared.setdefault((versions[0] or "empty") if versions else "none", []).append(os.path.basename(path))
    if issues:
        return issues
    if not declared:
        return []
    if len(declared) > 1:
        listed = "; ".join(f"{version} in {', '.join(names)}" for version, names in declared.items())
        return [f"src: the projects differ in <Version>: {listed}"]
    version = next(iter(declared))
    if not re.fullmatch(VERSION, version):
        return [f"src: <Version> is {version}, and a release needs one such as 1.2.0 or 1.2.0-preview.1"]
    newest = max(_changelog_versions(root), key=_ver, default=None)
    if newest and _ver(newest) > _ver(version):
        return [f"src: <Version> is {version}, and CHANGELOG.md has a section for {newest}"]
    return []


def _declared_versions(path: str) -> list[str]:
    """The <Version> properties of a project file; none when the file is not well-formed XML."""
    try:
        return release_version.declared_versions(path)
    except ElementTree.ParseError:
        return []


def lint_workflows(root: str) -> list[str]:
    """A release runs the gates and the systems of CI, so ci.yml and release.yml give package-ci.yml the same inputs. The
    input release is the only difference. When one of the two calls it, the other one must too. An expression is reported in
    either file, also when both have the same one: what it gives depends on the run, so a release can get another value than
    CI."""
    calls = []
    files = ("ci.yml", "release.yml")
    for name in files:
        try:
            calls.append(_package_ci_inputs(os.path.join(root, ".github", "workflows", name)))
        except ValueError as error:
            return [f".github/workflows/{name}: {error}"]
    ci, release = calls
    if ci is None and release is None:
        return []
    if ci is None or release is None:
        name, other = files if ci is None else reversed(files)
        return [f".github/workflows/{name}: no call of package-ci.yml, while {other} has one"]
    names = sorted((ci.keys() | release.keys()) - {"release"})
    computed = [f".github/workflows/{file}: input {name} of package-ci.yml is an expression, which can give a release another "
                "value than CI; write the value itself"
                for file, inputs in zip(files, calls) for name in names if "${{" in inputs.get(name, "")]
    return computed or [
        f".github/workflows/release.yml: input {name} of package-ci.yml is {_shown(release.get(name))}, "
        f"in ci.yml it is {_shown(ci.get(name))}"
        for name in names if ci.get(name) != release.get(name)]


def _shown(value: 'str | None') -> str:
    """The value of an input in a message: a block value as its | and the list of its lines, each in quotes."""
    if value is None:
        return "not set"
    block, *lines = value.split("\n")
    return f"{block} {lines}" if lines else value or "empty"


def lint_layout(root: str, package: str) -> list[str]:
    """package-ci.yml packs and tests what its inputs name, so a project they leave out ships and runs nowhere, and
    package-publish fails a release with other packages than its inputs name. ci.yml is enough for package-ci.yml: release.yml
    has the same inputs, and lint_workflows reports a call that cannot be read and an expression."""
    shipped = family_sync.packages(root, package)
    adapters = set(_adapters(root, package))
    there = {"package": {package}, "has-core": {"true" if package in shipped else "false"}, "adapters": adapters,
             "test-frameworks": family_sync.tested_frameworks(root, package) - adapters}
    try:
        out = _layout_issues("ci.yml", PACKAGE_CI, _package_ci_inputs(os.path.join(root, ".github", "workflows", "ci.yml")), there)
    except ValueError:
        out = []
    try:
        published = _publish_inputs(os.path.join(root, ".github", "workflows", "release.yml"))
    except ValueError:
        return [*out, f".github/workflows/release.yml: {UNREADABLE_PUBLISH}"]
    del there["test-frameworks"]
    out += [f".github/workflows/release.yml: input {name} of {PACKAGE_PUBLISH} is an expression; write the value itself"
            for name in there if "${{" in (published or {}).get(name, "")]
    return out + _layout_issues("release.yml", PACKAGE_PUBLISH, published, there)


def _layout_issues(file: str, called: str, inputs: 'dict[str, str] | None', there: dict[str, set[str]]) -> list[str]:
    """The inputs that name something else than there is; none without a call. Another check reports an expression."""
    out = []
    for name, expected in there.items() if inputs is not None else ():
        value = inputs.get(name, LAYOUT_DEFAULTS[name])
        # The names, as package_layout.sh splits them; those of a block value are below its |. A boolean can be in quotes.
        given = value.split("\n", 1)[-1].strip("'").split()
        if "${{" not in value and sorted(given) != sorted(expected):
            out.append(f".github/workflows/{file}: input {name} of {called} is {_listed(given)}"
                       f"{'' if name in inputs else ' (the default)'}, for the projects in src and tests it is {_listed(expected)}")
    return out


def _publish_inputs(path: str) -> 'dict[str, str] | None':
    """The inputs of the step that calls package-publish; None without such a step. As for package-ci.yml, one line outside
    comments names it, the one with uses:. The family writes with: below that line, and every call needs inputs, so a ValueError
    says that something is written in a way this does not read, also when there is no with: there."""
    lines = [line.rstrip() for line in _read(path).splitlines() if line.strip()] if os.path.isfile(path) else []
    calls = [number for number, line in enumerate(lines) if PACKAGE_PUBLISH in line and not _is_comment(line)]
    if not calls:
        return None
    call = calls[0]
    if len(calls) > 1 or not PUBLISH_RE.match(lines[call]):
        raise ValueError(UNREADABLE_PUBLISH)
    depth = lines[call].index("uses:")
    step = _deeper(lines[call + 1:], depth - 1)
    given = next((number for number, line in enumerate(step) if WITH_RE.match(line) and _depth(line) == depth), None)
    if given is None:
        raise ValueError(UNREADABLE_PUBLISH)
    return _read_inputs(_deeper(step[given + 1:], depth))


def _listed(names: Iterable[str]) -> str:
    return " ".join(sorted(names)) or "empty"


def _package_ci_inputs(path: str) -> 'dict[str, str] | None':
    """The inputs of the job of a workflow that calls package-ci.yml, without comments and quotes; None without such a job.
    This reads the way the family writes its workflows, not all of YAML: outside comments, one line names package-ci.yml, the
    one with uses:. A ValueError says that something is written in another way, as a difference could then go unseen."""
    lines = [line.rstrip() for line in _read(path).splitlines() if line.strip()] if os.path.isfile(path) else []
    calls = [number for number, line in enumerate(lines) if PACKAGE_CI in line and not _is_comment(line)]
    if not calls:
        return None
    call = calls[0]
    if len(calls) > 1 or not PACKAGE_CI_RE.match(lines[call]):
        raise ValueError(UNREADABLE_CALL)
    depth = _depth(lines[call])
    header = call - 1 - len(_deeper(reversed(lines[:call]), depth - 1))
    if header < 0 or not JOB_RE.match(lines[header]):
        raise ValueError(UNREADABLE_CALL)
    job = _deeper(lines[header + 1:], depth - 1)
    keys = {}
    for number, line in enumerate(job):
        if _depth(line) == depth and not _is_comment(line):
            key = JOB_KEY_RE.match(line)
            if not key:
                raise ValueError(UNREADABLE_CALL)
            keys[key["name"]] = number
    if "with" not in keys:
        return {}
    if not WITH_RE.match(job[keys["with"]]):
        raise ValueError(UNREADABLE_CALL)
    return _read_inputs(_deeper(job[keys["with"] + 1:], depth))


def _read_inputs(lines: list[str]) -> dict[str, str]:
    """The inputs in the lines below with:. A line of a block value counts whatever it starts with, also a #. It starts with
    as many spaces as the first line of the value, or more; a comment with fewer ends the value. A boolean, which can also be
    written as True or TRUE, comes in small letters; one in quotes keeps them: it is text, and no value for a boolean input.
    A block value comes as its | and its lines, with a line break before each: no other value has one."""
    inputs: dict[str, str] = {}
    name = block = ""
    values: list[str] = []
    outer = 0
    for line in lines:
        if block and _depth(line) > outer:
            outer = outer if values else _depth(line) - 1
            values.append(line.strip())
            inputs[name] = "\n".join([block, *values])
        elif _is_comment(line):
            block = ""
        else:
            found = INPUT_RE.match(line)
            if not found:
                raise ValueError(UNREADABLE_CALL)
            name, block, outer, values = found["name"], found["block"] or "", _depth(line), []
            inputs[name] = value = found["quoted"] or found["plain"] or ""
            if value in BOOLEANS:
                inputs[name] = f"'{value}'" if found["quoted"] else value.lower()
    return inputs


def _deeper(lines: Iterable[str], depth: int) -> list[str]:
    """The first lines that start with more spaces than depth. A comment does not end them."""
    return list(itertools.takewhile(lambda line: _depth(line) > depth or _is_comment(line), lines))


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("#")


def _depth(line: str) -> int:
    """The number of spaces a line starts with."""
    return len(line) - len(line.lstrip(" "))


def _latest_release_line(root: str) -> 'str | None':
    """The X.Y of the newest release in CHANGELOG.md that is not a preview; None without one."""
    releases = [version for version in _changelog_versions(root) if "-" not in version]
    return max(releases, key=_ver).rpartition(".")[0] if releases else None


def _security_issues(root: str, package: str) -> list[str]:
    # Every package has the same version (lint_versions).
    declared = [_declared_versions(os.path.join(root, "src", name, f"{name}.csproj"))
                for name in family_sync.packages(root, package)]
    version = VERSION_RE.match(next(itertools.chain(*declared), ""))
    security = os.path.join(root, "SECURITY.md")
    if not version or not os.path.isfile(security):
        return []
    current, what = f"{version.group(1)}.{version.group(2)}", "the package version"
    release = _latest_release_line(root) if version.group(3).startswith("-") else None
    if release:
        # A preview gets no support of its own: the table keeps naming the latest release, when there is one.
        current, what = release, "the latest release in CHANGELOG.md"
    text = _read(security)
    _, found, section = text.partition("## Supported versions")
    rows = [line for line in section.splitlines() if line.startswith("|")][2:3] if found else []
    first = VERSION_LINE_RE.search(rows[0]) if rows else None
    if not first:
        return ["SECURITY.md: no supported-versions table with a `X.Y.x` first row"]
    if first.group(1) != current:
        return [f"SECURITY.md: first supported version line is {first.group(1)}.x, {what} is {current}.x"]
    return []


def project_frameworks(path: str) -> 'list[str] | None':
    """The target frameworks of a project file, in order; None when it declares none (it inherits them) or only an
    empty element."""
    found = FRAMEWORKS_RE.search(family_sync.read_xml(path))
    names = [name.strip() for name in found.group(2).split(";") if name.strip()] if found else []
    return names or None


def _net_versions(frameworks: list[str]) -> list[str]:
    """The .NET versions of the target frameworks (net10.0 gives 10.0), in order; other frameworks are left out."""
    versions = []
    for name in frameworks:
        match = NET_FRAMEWORK_RE.match(name)
        if match:
            versions.append(f"{match.group(1)}.{match.group(2)}")
    return versions


def is_roslyn_component(path: str) -> bool:
    """Whether the project file itself sets the IsRoslynComponent property to true unconditionally: a source generator
    or analyzer. Only a property declaration counts, a direct child of a PropertyGroup that is itself a direct child of
    the Project, with no Condition on either (an empty Condition is none, as in MSBuild). Item metadata of the same name,
    a setting inside a Choose or a Target, and a conditioned declaration do not count; conditions are not evaluated, so
    a conditioned declaration is skipped even where its condition would hold. As in MSBuild, the last declaration wins,
    the name compares ignoring case, and the value is true when it is exactly `true` ignoring case (`'$(IsRoslynComponent)'
    == 'true'` in the Roslyn targets). Imported files are not read, as for the target frameworks. A file that is not
    well-formed XML is an ordinary project. The files are the repository's own project files."""
    try:
        root = ElementTree.fromstring(_read(path))
    except ElementTree.ParseError:
        return False
    value = ""
    for group in root:
        if _local_name(group) != "PropertyGroup" or _conditioned(group):
            continue
        for prop in group:
            if _local_name(prop).lower() == "isroslyncomponent" and not _conditioned(prop):
                value = "" if len(prop) else prop.text or ""
    return value.lower() == "true"


def _conditioned(element: ElementTree.Element) -> bool:
    """Whether an element has a Condition; MSBuild treats an empty one as none."""
    return element.get("Condition", "") != ""


def _local_name(element: ElementTree.Element) -> str:
    """An element's name without its XML namespace (older project files declare the MSBuild namespace)."""
    return element.tag.rsplit("}", 1)[-1]


def _project_issues(root: str, expected: list[str], reference: str) -> list[str]:
    out = []
    for path in sorted(glob.glob(os.path.join(root, "src", "**", "*.csproj"), recursive=True)
                       + glob.glob(os.path.join(root, "tests", "**", "*.csproj"), recursive=True)):
        name = os.path.relpath(path, root).replace(os.sep, "/")
        frameworks = project_frameworks(path)
        if name == reference or frameworks is None:
            continue
        if is_roslyn_component(path):
            if set(frameworks) != set(ROSLYN_FRAMEWORKS):
                out.append(f"{name}: a Roslyn component targets {';'.join(ROSLYN_FRAMEWORKS)}, the target the C# "
                           f"compiler loads it from; it targets {';'.join(frameworks)}")
        elif set(frameworks) != set(expected):
            out.append(f"{name}: target frameworks {';'.join(frameworks)} differ from {';'.join(expected)} of {reference}")
    return out


def _readme_net_issues(name: str, text: str, versions: list[str], required: bool) -> list[str]:
    """The .NET badge and the requirements line of one README against the .NET versions of the packages."""
    out = []
    wanted = " | ".join(versions)
    badges = NET_BADGE_RE.findall(text)
    if not badges and required:
        out.append(f"{name}: no .NET badge (img.shields.io/badge/.NET-...) naming {wanted}")
    for badge in badges:
        # shields.io writes a space as %20 or _; the versions are separated by | (%7C).
        named = [part.strip() for part in urllib.parse.unquote(badge).replace("_", " ").split("|")]
        if set(named) != set(versions):
            out.append(f"{name}: .NET badge names {' | '.join(named)}, the packages target {wanted}")
    majors = {version.split(".")[0] for version in versions}
    stated = [mentioned for line in text.splitlines() if FLOOR_RE.search(line) or REQUIREMENTS_RE.search(line)
              if (mentioned := set(NET_MENTION_RE.findall(line)))]
    if not stated and required:
        out.append(f"{name}: no requirements line names a .NET version (the packages target {wanted})")
    return out + [f"{name}: the requirements line names .NET {', '.join(sorted(mentioned, key=int))}, "
                  f"the packages target .NET {', '.join(sorted(majors, key=int))}" for mentioned in stated if mentioned != majors]


def lint_frameworks(root: str, package: str) -> list[str]:
    """Target frameworks that drift by hand: every project lists those of the TUnit adapter, or of the core in a repository
    without one (a Roslyn component targets netstandard2.0 instead), and every README's .NET badge and requirements line name
    the same .NET versions. Nothing to compare when that project declares none."""
    shipped = family_sync.packages(root, package)
    adapter = package + family_sync.TUNIT_SUFFIX
    name = adapter if adapter in shipped else next(iter(shipped), None)
    reference = f"src/{name}/{name}.csproj"
    expected = project_frameworks(os.path.join(root, *reference.split("/"))) if name else None
    if not expected:
        return []
    out = _project_issues(root, expected, reference)
    versions = _net_versions(expected)
    if not versions:
        return out
    required = _required_readmes(package, _adapters(root, package))
    for name in sorted(required.union(_readmes(root))):
        readme = os.path.join(root, *name.split("/"))
        if os.path.isfile(readme):  # a missing required README is reported by the check on the minimums
            out += _readme_net_issues(name, _read(readme), versions, name in required)
    return out


def lint_readme_facts(root: str, package: str) -> list[str]:
    """README facts that drift by hand: the minimum of a test framework, the family list and the supported-versions table."""
    return _floor_issues(root, package) + _family_issues(root, package) + _security_issues(root, package)


def main(argv: list[str]) -> int:
    root = argv[1] if len(argv) > 1 else "."
    issues = []
    changelog = os.path.join(root, "CHANGELOG.md")
    if os.path.isfile(changelog):
        issues += [f"CHANGELOG.md: {x}" for x in lint_changelog(changelog)]
    for csproj in sorted(glob.glob(os.path.join(root, "src", "**", "*.csproj"), recursive=True)):
        issues += lint_tags(csproj)
    issues += lint_versions(root)
    issues += lint_workflows(root)
    issues += lint_spelling(root, _tracked_files(root))
    drift: list[str] = []
    package = package_of(root)
    if not package:
        issues.append(family_sync.NO_PACKAGE)
    else:
        issues += lint_layout(root, package)
        issues += lint_readme_facts(root, package)
        issues += lint_frameworks(root, package)
        drift = family_sync.check(root, package)
        issues += drift
    if issues:
        print(f"FAIL ({len(issues)} issue(s)):")
        for issue in issues:
            print("  - " + issue)
        if drift:
            print("Update the shared files with: python3 .assertions-ci/scripts/family_sync.py --write")
        return 1
    print("OK  changelog, package tags, versions, workflow inputs, spelling, README facts, target frameworks and family "
          "templates conform")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
