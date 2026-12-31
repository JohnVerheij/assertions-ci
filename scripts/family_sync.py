"""Family templates: check a package repository against the shared files, or write them into it.

Usage: family_sync.py [--write] [<repo root>]  (default: the current directory)

The templates live in templates/package/ of assertions-ci, with the repository's path; a template may end in
.template, which the written file drops (the workflow callers do, so no tool in assertions-ci reads them as workflows,
and so does docs/docfx.json, whose {{packages}} line is not valid JSON). Placeholders:
- {{Package}}: the package name without the test framework (from src/<Package>.TUnit/; without a TUnit adapter from
  src/<Package>/, and without a core from src/<Package>.<test framework>/); {{domain}}: its documentation domain; {{repository}}: the name of the repository;
- {{assertions-ci}}: the assertions-ci pin of the repository's own ci.yml, so every caller uses the same commit;
- a line starting with {{packages}} is written once for each package the repository ships, the core first, with {{package}} its
  name and {{comma}} a comma, except in the last one;
- {{Smoke}} in the path of a template: it is written for each smoke test project (tests/{{Smoke}}/NuGet.config), and {{Smoke}}
  in its text is the name of that project.
Pinned versions of other actions (`uses: owner/action@<sha> # vX`) are not compared: Renovate updates them per
repository. The assertions-ci pins are compared: every caller must use the pin of ci.yml.

Without --write: lists every template file that is missing or differs, every obsolete file the family now shares from
assertions-ci, and every required local tool missing from .config/dotnet-tools.json; exit 1 when there is any.
With --write: writes the differing files (keeping the repository's own pins of other actions) and deletes the
obsolete ones, then lists the missing local tools, which it cannot add itself; exit 1 when there is any.
"""
import difflib
import glob
import json
import os
import re
import sys

TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "templates", "package")
TEMPLATE_SUFFIX = ".template"
TUNIT_SUFFIX = ".TUnit"
SMOKE_SUFFIX = ".SmokeTest"
PACKAGES_LINE = "{{packages}}"
PACKAGE_RE = re.compile(r"[A-Z][A-Za-z0-9]*Assertions")
ADAPTER_RE = re.compile(rf"({PACKAGE_RE.pattern})\..+")
NOT_PACKABLE_RE = re.compile(r"<IsPackable>\s*false\s*</IsPackable>", re.IGNORECASE)
XML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

# The issue of a repository for which package_name finds nothing.
NO_PACKAGE = "no project of a package: src/<Package>/<Package>.csproj or src/<Package>.<name>/<Package>.<name>.csproj"

# Files that moved into assertions-ci (scripts/, codeql/); a repository that still has them is out of date.
OBSOLETE = (
    ".github/family-lint.py",
    ".github/test_family_lint.py",
    ".github/docs-linkcheck.py",
    ".github/test_docs_linkcheck.py",
    ".github/codeql/codeql-config.yml",
)

# Local tools the shared workflows run: the coverage merge, the release SBOM, the documentation site.
REQUIRED_TOOLS = ("dotnet-reportgenerator-globaltool", "cyclonedx", "docfx")

# Pins of other actions; the negative lookahead leaves the assertions-ci pins to the comparison.
ACTION_PIN_RE = re.compile(r"(uses: (?!JohnVerheij/assertions-ci/)([^@\s]+)@)([0-9a-f]{40}(?: # \S+)?)")
ACI_PIN_RE = re.compile(r"uses: JohnVerheij/assertions-ci/\.github/workflows/package-ci\.yml@([0-9a-f]{40}(?: # \S+)?)")


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read().replace("\r\n", "\n")


def read_xml(path: str) -> str:
    """The text of a project or props file without its comments: what is commented out does not count."""
    return XML_COMMENT_RE.sub("", _read(path))


def template_files() -> list[str]:
    """Every template, as the repository-relative path it is written to (forward slashes, no .template suffix), with
    {{Smoke}} in the path still a placeholder (render_path fills it in)."""
    root = os.path.normpath(TEMPLATES)
    files = []
    for directory, _, names in os.walk(root):
        for name in names:
            rel = os.path.relpath(os.path.join(directory, name), root).replace(os.sep, "/")
            files.append(rel[: -len(TEMPLATE_SUFFIX)] if rel.endswith(TEMPLATE_SUFFIX) else rel)
    return sorted(files)


def template_path(rel: str) -> str:
    """The template file of a repository-relative path."""
    path = os.path.join(TEMPLATES, rel)
    return path if os.path.isfile(path) else path + TEMPLATE_SUFFIX


def render_path(rel: str, smoke_test: str) -> str:
    """The repository-relative path of a template for one smoke test project: {{Smoke}} becomes its name."""
    return rel.replace("{{Smoke}}", smoke_test)


def read_template(rel: str) -> str:
    """The text of the template for a repository-relative path, with LF line endings."""
    return _read(template_path(rel))


def package_name(root: str) -> 'str | None':
    """The package name of the repository, without the test framework: that of its TUnit adapter, from src/<Package>.TUnit/;
    without one that of its core package, from src/<Package>/; and without a core that of another adapter, from
    src/<Package>.<name>/. A project that turns packing off counts for none of them."""
    names = [name for name in _projects(root, "src") if _packs(root, name)]
    tunit = [name[: -len(TUNIT_SUFFIX)] for name in names if name.endswith(TUNIT_SUFFIX)]
    cores = [name for name in names if PACKAGE_RE.fullmatch(name)]
    others = [match.group(1) for name in names if (match := ADAPTER_RE.fullmatch(name))]
    return next(iter(tunit + cores + others), None)


def packages(root: str, package: str) -> list[str]:
    """The packages the repository ships, the core first: the projects in src named after the package that do not turn packing
    off, as an analyzer does that ships inside another package."""
    return [name for name in _projects(root, "src")
            if (name == package or name.startswith(package + ".")) and _packs(root, name)]


def tested_frameworks(root: str, package: str) -> set[str]:
    """The test frameworks with a test project or a smoke test project: tests/<Package>.<name>.Tests and
    tests/<Package>.<name>.SmokeTest."""
    project = re.compile(rf"{re.escape(package)}\.(.+)(?:\.Tests|{re.escape(SMOKE_SUFFIX)})")
    return {match.group(1) for name in _projects(root, "tests") if (match := project.fullmatch(name))}


def smoke_tests(root: str, package: str) -> list[str]:
    """The names of the smoke test projects: those in tests, and one for each adapter, which needs one."""
    found = {name for name in _projects(root, "tests") if name.startswith(package + ".") and name.endswith(SMOKE_SUFFIX)}
    return sorted(found | {name + SMOKE_SUFFIX for name in packages(root, package) if name != package})


def _packs(root: str, name: str) -> bool:
    """Whether a project in src makes a package: it does not turn packing off."""
    return not NOT_PACKABLE_RE.search(read_xml(os.path.join(root, "src", name, f"{name}.csproj")))


def _projects(root: str, folder: str) -> list[str]:
    """The projects of a folder that are named after their own folder, in order."""
    paths = glob.glob(os.path.join(root, folder, "*", "*.csproj"))
    names = [os.path.basename(path)[: -len(".csproj")] for path in paths]
    return sorted(name for path, name in zip(paths, names) if os.path.basename(os.path.dirname(path)) == name)


def assertions_ci_pin(root: str) -> 'str | None':
    """The assertions-ci pin (`<sha> # vX.Y.Z`) of the repository's ci.yml."""
    path = os.path.join(root, ".github", "workflows", "ci.yml")
    if not os.path.isfile(path):
        return None
    match = ACI_PIN_RE.search(_read(path))
    return match.group(1) if match else None


def render(text: str, package: str, shipped: list[str], pin: 'str | None', smoke_test: str = "") -> str:
    """The template text for one repository and the packages it ships. Raises ValueError when it needs an assertions-ci pin and
    there is none."""
    lines = []
    for line in text.split("\n"):
        if line.startswith(PACKAGES_LINE):
            line = line[len(PACKAGES_LINE):]
            lines += [line.replace("{{package}}", name).replace("{{comma}}", "" if name == shipped[-1] else ",")
                      for name in shipped]
        else:
            lines.append(line)
    adapter = package + TUNIT_SUFFIX
    values = {"{{Package}}": package, "{{domain}}": package.lower() + ".dev", "{{Smoke}}": smoke_test,
              "{{repository}}": adapter if adapter in shipped else package}
    text = "\n".join(lines)
    for placeholder, value in values.items():
        text = text.replace(placeholder, value)
    if "{{assertions-ci}}" in text:
        if pin is None:
            raise ValueError("no assertions-ci pin in .github/workflows/ci.yml")
        text = text.replace("{{assertions-ci}}", pin)
    return text


def _without_pins(text: str) -> str:
    return ACTION_PIN_RE.sub(lambda m: m.group(1) + "PIN", text)


def _keep_pins(rendered: str, existing: str) -> str:
    """The rendered text with the existing file's pin for every action both of them use."""
    pins = {m.group(2): m.group(3) for m in ACTION_PIN_RE.finditer(existing)}
    return ACTION_PIN_RE.sub(lambda m: m.group(1) + pins.get(m.group(2), m.group(3)), rendered)


def _first_difference(expected: str, actual: str) -> int:
    matcher = difflib.SequenceMatcher(a=expected.split("\n"), b=actual.split("\n"), autojunk=False)
    for tag, first, _, _, _ in matcher.get_opcodes():
        if tag != "equal":
            return first + 1
    return 0


def _tool_issues(root: str) -> list[str]:
    path = os.path.join(root, ".config", "dotnet-tools.json")
    if not os.path.isfile(path):
        return [".config/dotnet-tools.json: missing (required local tools: " + ", ".join(REQUIRED_TOOLS)
                + "; create it with dotnet new tool-manifest)"]
    tools = json.loads(_read(path)).get("tools", {})
    return [f".config/dotnet-tools.json: missing the local tool {tool} (add it: dotnet tool install --local {tool})"
            for tool in REQUIRED_TOOLS if tool not in tools]


def _expected(root: str, package: str) -> 'tuple[dict[str, str], list[str]]':
    """The rendered template of every file by its path in the repository, and the issues of templates that could not
    be rendered."""
    shipped, pin = packages(root, package), assertions_ci_pin(root)
    expected, issues = {}, []
    for rel in template_files():
        for smoke_test in smoke_tests(root, package) if "{{Smoke}}" in rel else [""]:
            path = render_path(rel, smoke_test)
            try:
                expected[path] = render(read_template(rel), package, shipped, pin, smoke_test)
            except ValueError as error:
                issues.append(f"{path}: cannot render the family template: {error}")
    return expected, issues


def check(root: str, package: str) -> list[str]:
    expected, issues = _expected(root, package)
    for rel, text in expected.items():
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            issues.append(f"{rel}: missing (family template)")
            continue
        actual = _read(path)
        if _without_pins(actual) != _without_pins(text):
            line = _first_difference(_without_pins(text), _without_pins(actual))
            issues.append(f"{rel}: differs from the family template (first difference at line {line})")
    issues += [f"{rel}: obsolete, now shared from assertions-ci" for rel in OBSOLETE
               if os.path.isfile(os.path.join(root, rel))]
    return issues + _tool_issues(root)


def write(root: str, package: str) -> list[str]:
    """Writes the differing template files and deletes the obsolete ones. Returns what changed."""
    expected, issues = _expected(root, package)
    if issues:
        raise ValueError("; ".join(issues))
    changed = []
    for rel, text in expected.items():
        path = os.path.join(root, rel)
        if os.path.isfile(path):
            existing = _read(path)
            if _without_pins(existing) == _without_pins(text):
                continue
            text = _keep_pins(text, existing)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        changed.append(f"wrote {rel}")
    for rel in OBSOLETE:
        path = os.path.join(root, rel)
        if os.path.isfile(path):
            os.remove(path)
            changed.append(f"deleted {rel}")
    return changed


def main(argv: list[str]) -> int:
    args = argv[1:]
    write_mode = "--write" in args
    paths = [arg for arg in args if arg != "--write"]
    root = paths[0] if paths else "."
    package = package_name(root)
    if not package:
        print(f"::error::{root}: {NO_PACKAGE}")
        return 1
    if write_mode:
        try:
            changed = write(root, package)
        except ValueError as error:
            print(f"::error::{error}")
            return 1
        print("\n".join(changed) if changed else "Nothing to write: the repository matches the family templates.")
        tools = _tool_issues(root)
        if tools:
            print(f"FAIL ({len(tools)} issue(s)) left to fix by hand:")
            for issue in tools:
                print("  - " + issue)
            return 1
        return 0
    issues = check(root, package)
    if issues:
        print(f"FAIL ({len(issues)} issue(s)); family_sync.py --write updates the template files and obsolete files:")
        for issue in issues:
            print("  - " + issue)
        return 1
    print("OK  the repository matches the family templates")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
