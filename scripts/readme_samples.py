#!/usr/bin/env python3
"""Turns the C# samples of a package repository's READMEs into a project that compiles them against the packed packages.

Usage: readme_samples.py <package> <version> <projects> [<repo root>]

<projects> has a line per smoke test project: its name (<Package>.<test framework>.SmokeTest) and its target frameworks. For
each it writes tests/.readme-samples/<test framework>/ (not committed): ReadmeSamples.csproj with the SDK, the package
references (with their conditions on the target framework and the native publish), OutputType and EnableNUnitRunner of the
smoke test project, the packages of this repository at the packed version, implicit usings and nullable reference types on, as
in a consumer's project; and one generated file per sample. The NuGet.config of the smoke tests goes to tests/.readme-samples/.
`dotnet build` on a project then compiles every sample, and a nullable warning in one is an error.
The conventions:
- a fenced block whose info string starts with csharp, cs or c# is a sample; `csharp no-compile` opts a block out
  (pseudo code, a deliberately wrong example, an excerpt that cannot stand on its own), and a block inside a block quote
  is no sample (a quote is an aside, such as an example of a mistake);
- a sample compiles in the project of every test framework. `csharp NUnit` compiles in that of NUnit only, and more names,
  as in `csharp MSTest NUnit`, in those of each. The name is the one in the name of the smoke test project, in any case;
- a sample may mix what a consumer writes in different places: its leading using and preprocessor directives go to the
  top of the file, each top-level type or namespace declaration into the sample's namespace, each member declaration
  (one that starts with an attribute, an access modifier or readonly) into a class, and every other line, in order,
  into the body of an async method of that class. A line inside an open string, comment, bracket, or an unfinished
  statement or declaration stays with the line before it. An #if can stand around any of these, or around the whole
  sample. A sample with a file-scoped namespace compiles as a file of its own, its namespace prefixed with the sample's (so
  two samples may declare the same types);
- the samples of a test framework are one assembly, so an assembly attribute that an earlier sample has is left out, and a
  using that only this attribute misses shows in the first of those samples only. Comments and spaces do not count, but the
  same text under another #if, or with a name that is another using alias, is another attribute;
- tests/ReadmeSamples.Prelude.cs, when present, declares what samples use without declaring it themselves: types in
  namespace ReadmeSamples, and members of `public partial class Prelude` there, which every wrapping class derives from;
  tests/ReadmeSamples.Prelude.<test framework>.cs does so for one test framework;
- #line directives map every part back to its README line, so a compiler error names the README line.

Exit codes: 0 when the project is written, 2 for wrong arguments, and 3 when a README has a code block that no fence
closes. The workflow fails on 3 in every mode: GitHub and nuget.org would render the rest of that README, or of the
list item or block quote that ends the block, as code.
"""
import glob
import itertools
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from xml.sax.saxutils import escape, quoteattr

import markdown_fences

OUTPUT = os.path.join("tests", ".readme-samples")
SMOKE_SUFFIX = ".SmokeTest"
# What makes the smoke test project a test project of its framework, besides its SDK and packages: xUnit.net v3 needs an
# executable, and NUnit runs as one with this property.
COPIED_PROPERTIES = ("OutputType", "EnableNUnitRunner")
DEFAULT_SDK = "Microsoft.NET.Sdk"
# The properties that mean the same in the generated project: a build there is never a native publish.
SHARED_PROPERTY_RE = re.compile(r"TargetFramework|PublishAot", re.IGNORECASE)
PRELUDE = "ReadmeSamples.Prelude"
LANGUAGES = ("csharp", "cs", "c#")
OPT_OUT = "no-compile"
# The exit code for a README code block that no fence closes; package-ci.yml fails on it in report mode too.
UNCLOSED_FENCE_EXIT = 3
USING_RE = re.compile(r"^\s*(global\s+)?using\s+((static\s+)?[\w.:<>,\s]+|\w+\s*=\s*[^;]+)\s*;\s*(//.*)?$")
ALIAS_RE = re.compile(r"^(?:global\s+)?using\s+(\w+)\s*=\s*([^;]+);")
BRANCH_RE = re.compile(r"^\s*#\s*(if|elif|else|endif)\b(.*)")
REGION_RE = re.compile(r"^\s*#\s*(end)?region\b")
TYPE_RE = re.compile(r"^((public|internal|private|protected|file|sealed|static|abstract|partial|readonly|ref|unsafe|new)"
                     r"\s+)*(class|record|struct|interface|enum|namespace|delegate)\b")
# An access modifier, or readonly (never the start of a statement): a field, property, method or constructor.
MEMBER_RE = re.compile(r"^(public|private|protected|internal|static\s+readonly|readonly)\b")
ASSEMBLY_ATTRIBUTE_RE = re.compile(r"^\[\s*(assembly|module)\s*:")
NAMESPACE_RE = re.compile(r"^\s*namespace\s+((\w+)[\w.]*)")
FILE_SCOPED_NAMESPACE_RE = re.compile(r"^(\s*)namespace\s+([\w.]+)\s*;")
CODE = ("code",)
COMMENT = ("comment",)
VERBATIM = ("verbatim",)


class UnclosedFence(ValueError):
    """A fenced code block that no fence closes: GitHub and nuget.org render the rest of the README as code."""


class Sample:
    """One C# block of a README: its file, the README line of its first line, and its lines, in which a /* comment */ and
    a #region are blank, as their lines can end up in different places. `code` has the lines without comments and literals,
    `source` is the path the #line directives name (absolute in the generated project, so an error points at the README
    itself), and `words` the rest of its info string in lower case, which can name test frameworks."""

    def __init__(self, readme: str, first_line: int, lines: list[str], source: 'str | None' = None,
                 words: Iterable[str] = ()):
        self.readme = readme
        self.first_line = first_line
        self.lines = _blanked(lines)
        self.code = _codes(self.lines)
        self.source = source or readme
        self.words = frozenset(word.lower() for word in words)

    def compiles_in(self, framework: str, frameworks: Iterable[str]) -> bool:
        """Whether the sample belongs to a test framework: it names that one, or none of all the frameworks."""
        named = self.words & {name.lower() for name in frameworks}
        return not named or framework.lower() in named


class Part:
    """A run of sample lines that compiles in one place: a type, a member or statements. `numbers` has the index of each line
    in the sample, as a comment between two lines can be left out. `last_code` is its last line of code (literals and comments
    removed) and `only_attributes` whether every line of code so far is an attribute, which together tell whether the part has
    ended."""

    def __init__(self, kind: str, start: int, lines: Iterable[str] = ()):
        self.kind = kind
        self.start = start
        self.lines = list(lines)
        self.numbers = list(range(start, start + len(self.lines)))
        self.last_code = ""
        self.only_attributes = True

    def cut(self, index: int, kind: str) -> 'Part':
        """Takes the lines from an index on away, as a part of their own."""
        rest = Part(kind, self.numbers[index])
        rest.lines, self.lines = self.lines[index:], self.lines[:index]
        rest.numbers, self.numbers = self.numbers[index:], self.numbers[:index]
        return rest

    def add(self, index: int, line: str, code: str) -> None:
        self.numbers.append(index)
        self.lines.append(line)
        if code and not code.startswith("#"):
            self.last_code = code
            self.only_attributes = self.only_attributes and code.startswith("[")

    def is_open(self) -> bool:
        """Whether the next line belongs to this part whatever it starts with: a declaration with only attributes so far,
        or any part whose last line of code ends in neither ; nor } (a call chain, an assignment, an argument list). An
        attribute of the assembly belongs to no declaration: it ends with its last bracket."""
        if self.kind == "assembly":
            return False
        if self.kind != "statements" and self.only_attributes:
            return True
        return bool(self.last_code) and not self.last_code.endswith((";", "}"))


def _pieces(line: str, state: tuple) -> 'tuple[list[tuple[str, str]], tuple]':
    """The pieces of a line, each with its kind: code, literal, comment (//) or block (a /* comment). And the state the line ends
    in: code, or inside a /* comment, a verbatim string or a raw string (with its number of quotes), which can all span lines."""
    if state == CODE and line.lstrip().startswith("#"):
        # A directive has no literals and no /* comments: the text of a #region can have a quote of its own.
        directive, slashes, comment = line.partition("//")
        return [("code", directive), ("comment", slashes + comment)], CODE
    pieces, index = [], 0
    while index < len(line):
        start, kind = index, "literal"
        if state != CODE:
            kind = "block" if state == COMMENT else kind
            end = _open_end(line, index, state)
            index, state = (len(line), state) if end < 0 else (end, CODE)
        elif line.startswith("//", index):
            kind, index = "comment", len(line)
        elif line.startswith("/*", index):
            kind, index, state = "block", index + 2, COMMENT
        elif line[index] == '"':
            index, state = _string_start(line, index)
        elif line[index] == "'":
            index = _regular_end(line, index)
        else:
            kind, index = "code", index + 1
        pieces.append((kind, line[start:index]))
    return pieces, state


def _code(line: str, state: tuple) -> 'tuple[str, tuple]':
    """The code of a line, without comments and literals, and the state the line ends in."""
    pieces, state = _pieces(line, state)
    return "".join(text for kind, text in pieces if kind == "code"), state


def _codes(lines: Iterable[str]) -> list[str]:
    """The code of each line, without comments and literals: a directive or a namespace in one of those is none."""
    codes, state = [], CODE
    for line in lines:
        code, state = _code(line, state)
        codes.append(code)
    return codes


def _blanked(lines: Iterable[str]) -> list[str]:
    """The lines with spaces for every /* comment */, so that the code around one keeps its column, and without a #region."""
    out, state = [], CODE
    for line in lines:
        if state == CODE and REGION_RE.match(line):
            line = ""
        pieces, state = _pieces(line, state)
        out.append("".join(" " * len(text) if kind == "block" else text for kind, text in pieces))
    return out


def _open_end(line: str, start: int, state: tuple) -> int:
    """The index after the end of the comment or string that is open at `start`, or -1 when that is not on this line."""
    if state == VERBATIM:
        return _verbatim_end(line, start)
    close = "*/" if state == COMMENT else '"' * state[1]
    end = line.find(close, start)
    return end if end < 0 else end + len(close)


def _string_start(line: str, start: int) -> 'tuple[int, tuple]':
    """The index after the first quotes of a string that can span lines, or after a regular string, and the state there."""
    quotes = len(line[start:]) - len(line[start:].lstrip('"'))
    if quotes >= 3:
        return start + quotes, ("raw", quotes)
    prefix = line[max(0, start - 2):start]
    if "@" in prefix:
        return start + 1, VERBATIM
    return (_interpolated_end if "$" in prefix else _regular_end)(line, start), CODE


def _interpolated_end(line: str, start: int) -> int:
    """The index after an interpolated string that starts at `start`: a string between its braces has quotes of its own."""
    index, depth = start + 1, 0
    while index < len(line):
        char = line[index]
        if depth and char in "\"'":
            index = _string_start(line, index)[0] if char == '"' else _regular_end(line, index)
            continue
        if not depth and (char == "\\" or line.startswith("{{", index)):
            index += 1
        elif not depth and char == '"':
            return index + 1
        elif char in "{}":
            depth = max(0, depth + (1 if char == "{" else -1))
        index += 1
    return index


def _verbatim_end(line: str, start: int) -> int:
    """The index after the closing quote of a verbatim string ("" is an escaped quote), or -1 on this line."""
    index = start
    while index < len(line):
        if line[index] == '"':
            if line[index + 1:index + 2] == '"':
                index += 2
                continue
            return index + 1
        index += 1
    return -1


def _regular_end(line: str, start: int) -> int:
    """The index after a regular string or character literal that starts at `start` (backslash escapes)."""
    quote, index = line[start], start + 1
    while index < len(line):
        if line[index] == "\\":
            index += 2
        elif line[index] == quote:
            return index + 1
        else:
            index += 1
    return index


def _declaration_kind(code: str) -> 'str | None':
    """assembly, type, member or None (a statement) for a line of code at the top level of a sample."""
    if ASSEMBLY_ATTRIBUTE_RE.match(code):
        return "assembly"
    if TYPE_RE.match(code):
        return "type"
    if code.startswith("[") or MEMBER_RE.match(code):
        return "member"
    return None


def _nesting(code: str) -> int:
    return sum(code.count(open_) - code.count(close) for open_, close in ("{}", "()", "[]"))


def parts_of(sample: Sample) -> 'tuple[list[tuple[int, str]], list[Part], int | None]':
    """The leading using and preprocessor directives, the parts, and the index of a file-scoped namespace line, which ends
    the parts: only assembly attributes can stand before it."""
    usings: 'list[tuple[int, str]]' = []
    parts: list[Part] = []
    current: 'Part | None' = None
    nesting, state, leading = 0, CODE, True
    for index, line in enumerate(sample.lines):
        continues = state != CODE or nesting > 0 or (current is not None and current.is_open())
        code, state = _code(line, state)
        stripped = code.strip()
        directive = stripped.startswith("#")
        if leading and (directive or USING_RE.match(line)):
            usings.append((index, line.strip()))
            continue
        leading = leading and not stripped
        continues = continues or (directive and current is not None)
        if not continues and stripped and FILE_SCOPED_NAMESPACE_RE.match(stripped):
            return usings, parts, index
        if continues and current is not None:
            pass  # the line continues the current part
        elif not stripped:
            if current is None or current.kind != "statements":
                continue
        else:
            kind = _declaration_kind(stripped) or "statements"
            if current is None or kind != "statements" or current.kind != "statements":
                current = Part(kind, index)
                parts.append(current)
        if current.kind == "member" and current.only_attributes and TYPE_RE.match(stripped):
            current.kind = "type"
        current.add(index, line, stripped)
        nesting += 0 if directive else _nesting(stripped)
    return usings, parts, None


def samples_of(readme: str, text: str, source: 'str | None' = None) -> 'tuple[list[Sample], int]':
    """The compiled samples of one README, and how many C# blocks opt out. Raises UnclosedFence for a block that no
    fence closes."""
    samples, skipped = [], 0
    lines = markdown_fences.lines_of(text)
    found = markdown_fences.blocks(lines)
    unclosed = markdown_fences.unclosed(found)
    if unclosed:
        rest = "README" if unclosed.end == len(lines) else "list item or block quote"
        raise UnclosedFence(f"{readme}:{unclosed.start + 1}: this code block is never closed, so the rest of the {rest} "
                            "renders as code. A closing fence has nothing but the fence characters on its line.")
    for block in found:
        info = block.info.split()
        if info and info[0].lower() in LANGUAGES and not block.quoted:
            if OPT_OUT in info[1:]:
                skipped += 1
            else:
                samples.append(Sample(readme, block.start + 2, lines[block.start + 1:block.end], source, info[1:]))
    return samples, skipped


def _line(sample: Sample, index: int) -> str:
    return f'#line {sample.first_line + index} "{sample.source}"'


def _emit(sample: Sample, part: Part) -> list[str]:
    """The lines of a part with the #if they are under, which starts and ends here: other parts of it can be elsewhere. The
    lines that were left out are empty, as a #line in between does not count where the condition is false."""
    before = [f"#{name} {condition}".rstrip() for name, condition in _branch(sample.code[:part.numbers[0]])]
    after = _branch(sample.code[:part.numbers[-1] + 1])
    lines = []
    for previous, number, line in zip([part.numbers[0], *part.numbers], part.numbers, part.lines):
        lines += [""] * (number - previous - 1) + [line]
    return [_line(sample, part.numbers[0] - len(before)), *before, *lines, *["#endif" for name, _ in after if name == "if"],
            "#line default"]


def _branch(codes: list[str]) -> 'tuple[tuple[str, str], ...]':
    """The #if, #elif and #else directives, with their conditions, that hold for what follows these lines of code."""
    branch: 'list[tuple[str, str]]' = []
    for match in filter(None, map(BRANCH_RE.match, codes)):
        name, condition = match.groups()
        if name == "endif":
            while branch and branch.pop()[0] != "if":
                pass
        elif name == "if" or branch:
            branch.append((name, " ".join(condition.split())))
    return tuple(branch)


def _condition(branch: 'tuple[tuple[str, str], ...]') -> str:
    """The condition for an #if of its own that holds where the code behind these directives compiles."""
    levels: list[list[str]] = []
    for name, condition in branch:
        if name == "if":
            levels.append([])
        else:
            levels[-1][-1] = f"!{levels[-1][-1]}"
        levels[-1].append(f"({condition or 'true'})")
    return " && ".join(term for level in levels for term in level) or "true"


def _attribute_text(lines: list[str]) -> str:
    """The text of an attribute without comments, and without spaces and line breaks outside its literals."""
    out, state = [], CODE
    for line in lines:
        pieces, state = _pieces(line, state)
        out += ["".join(text.split()) if kind == "code" else text for kind, text in pieces if kind != "comment"]
        if state != CODE:
            out.append("\n")
    return "".join(out)


def _without_repeated(sample: Sample, usings: 'list[tuple[int, str]]', parts: list[Part], seen: set[tuple]) -> list[Part]:
    """The parts without the assembly attributes in `seen`, those of earlier samples, to which it adds the ones of this sample.
    The same text is another attribute under another #if, and when a name in it is another alias. The directives after an
    attribute stay: a #nullable holds for what follows."""
    aliases = [match.groups() for _, line in usings if (match := ALIAS_RE.match(line))]
    kept, own = [], set()
    for part in parts:
        if part.kind == "assembly":
            codes = _codes(part.lines)
            end = len(codes) - sum(1 for _ in itertools.takewhile(lambda code: code.lstrip().startswith("#"), reversed(codes)))
            words = set(re.findall(r"\w+", " ".join(codes[:end])))
            used = tuple((name, "".join(target.split())) for name, target in aliases
                         if words & {name, name.removesuffix("Attribute")})
            attribute = (_attribute_text(part.lines[:end]), used, _branch(sample.code[:part.start]))
            own.add(attribute)
            if attribute in seen:
                if end == len(part.lines):
                    continue
                part = part.cut(end, part.kind)
        kept.append(part)
    seen |= own
    return kept


def _usings_of_attributes(sample: Sample, namespace: str, parts: list[Part], file_scoped: 'int | None') -> list[str]:
    """The using directives with which the assembly attributes of a sample find its types. Without a namespace a consumer's types
    are in the global one, and here in that of the sample. A type in a namespace of the sample goes by its full name. A
    namespace that is under an #if does not exist without it, and then neither does its using."""
    text = "\n".join(code for part in parts if part.kind == "assembly" for code in _codes(part.lines)
                     if not code.lstrip().startswith("#"))
    if not text:
        return []
    needed = {f"using {namespace};": [_condition(_branch(sample.code[:file_scoped or 0]))]}
    for index, code in enumerate(sample.code):
        match = NAMESPACE_RE.match(code)
        if match and re.search(rf"(?<![\w.]){re.escape(match.group(1))}\.", text):
            root = match.group(2)
            needed.setdefault(f"using {root} = {namespace}.{root};", []).append(_condition(_branch(sample.code[:index])))
    out = []
    for using, conditions in needed.items():
        out += [using] if "true" in conditions else [f"#if {' || '.join(conditions)}", using, "#endif"]
    return out


def render(sample: Sample, number: int, assembly_attributes: 'set[tuple] | None' = None) -> str:
    """The generated C# file of one sample. `assembly_attributes` holds those of the samples before it."""
    usings, parts, file_scoped = parts_of(sample)
    parts = _without_repeated(sample, usings, parts, set() if assembly_attributes is None else assembly_attributes)
    # The compiler turns nullable off in a generated file, whatever the project says.
    out = ["// <auto-generated/>", f"// Sample {number} of {sample.readme}, written by readme_samples.py.",
           "#nullable enable"]
    namespace = f"ReadmeSamples.Sample{number:03}"
    if usings:
        top = Part("usings", usings[0][0])
        for index, line in usings:
            top.add(index, line, line)
        out += _emit(sample, top)
    out += _usings_of_attributes(sample, f"global::{namespace}", parts, file_scoped)
    if file_scoped is not None:
        rest = Part("file", file_scoped, [
            FILE_SCOPED_NAMESPACE_RE.sub(lambda m: f"{m.group(1)}namespace {namespace}.{m.group(2)};", sample.lines[file_scoped], count=1),
            *sample.lines[file_scoped + 1:]])
        for part in parts + [rest]:
            out += _emit(sample, part)
        return "\n".join(out) + "\n"
    for part in parts:
        if part.kind == "assembly":
            out += _emit(sample, part)
    out += [f"namespace {namespace}", "{"]
    for part in parts:
        if part.kind == "type":
            out += _emit(sample, part)
    members = [part for part in parts if part.kind == "member"]
    statements = [part for part in parts if part.kind == "statements"]
    if members or statements:
        out += ["public partial class Sample : global::ReadmeSamples.Prelude", "{"]
        for part in members:
            out += _emit(sample, part)
        if statements:
            out += ["public async global::System.Threading.Tasks.Task RunAsync()", "{"]
            for part in statements:
                out += _emit(sample, part)
            out += ["}"]
        out += ["}"]
    return "\n".join(out + ["}"]) + "\n"


def _shared_condition(condition: 'str | None') -> 'str | None':
    """The condition when it is on the target framework (a per-framework version) or on the native publish; None for any other
    condition, which names the smoke project's own properties and does not apply to the generated project."""
    return condition if condition and SHARED_PROPERTY_RE.search(condition) else None


def _both(group_condition: 'str | None', item_condition: 'str | None') -> 'str | None':
    """The condition of an item: its group's and its own, both when there are two."""
    if group_condition and item_condition:
        return f"({group_condition}) and ({item_condition})"
    return group_condition or item_condition


def package_references(smoke_project: ET.Element, package: str, version: str) -> 'list[tuple[str | None, str, str]]':
    """The smoke project's package references as (condition, name, version), the packages of this repository at the packed
    version. A condition on the target framework, on the item or its item group, is kept (both, when both have one): the smoke
    project gives a dependency a version per framework that way (dpfa Proj0028 puts it on the group). So is one on the native
    publish, and MSBuild then leaves out what only that needs."""
    references = []
    for group in smoke_project.iter("ItemGroup"):
        group_condition = _shared_condition(group.get("Condition"))
        for item in group.findall("PackageReference"):
            name = item.get("Include", "")
            condition = _both(group_condition, _shared_condition(item.get("Condition")))
            own = name == package or name.startswith(f"{package}.")
            references.append((condition, name, version if own else item.get("Version", "")))
    return references


def copied_properties(smoke_project: ET.Element) -> str:
    """The lines of the generated project for the properties that it takes from the smoke project, without the ones under a
    condition: that is about the smoke test, such as its native publish."""
    groups = [group for group in smoke_project.findall("PropertyGroup") if not group.get("Condition")]
    found = [(name, element.text or "") for name in COPIED_PROPERTIES for group in groups
             for element in group.findall(name) if not element.get("Condition")]
    return "".join(f"    <{name}>{escape(value)}</{name}>\n" for name, value in found)


def _reference_groups(references: 'list[tuple[str | None, str, str]]') -> str:
    """The item groups of the references, one per condition, in the order the conditions first appear. The values are
    XML-quoted again: the parser decoded entities such as &lt; in them."""
    conditions: 'list[str | None]' = []
    for condition, _, _ in references:
        if condition not in conditions:
            conditions.append(condition)
    groups = []
    for condition in conditions:
        attribute = f" Condition={quoteattr(condition)}" if condition else ""
        items = "\n".join(f"    <PackageReference Include={quoteattr(name)} Version={quoteattr(version)} />"
                          for item_condition, name, version in references if item_condition == condition)
        groups.append(f"  <ItemGroup{attribute}>\n{items}\n  </ItemGroup>")
    return "\n".join(groups)


def project(smoke_project: ET.Element, package: str, version: str, frameworks: str, framework: str) -> str:
    """The generated project file for one test framework."""
    preludes = "\n".join(f"""    <Compile Include="../../{name}" Condition="Exists('../../{name}')" />"""
                         for name in (f"{PRELUDE}.cs", f"{PRELUDE}.{framework}.cs"))
    return f"""<Project Sdk={quoteattr(smoke_project.get("Sdk", DEFAULT_SDK))}>
  <!-- Generated by readme_samples.py from the smoke test project; compiles the README samples. Not committed. -->
  <PropertyGroup>
    <TargetFrameworks>{";".join(frameworks.split())}</TargetFrameworks>
{copied_properties(smoke_project)}    <AssemblyName>ReadmeSamples</AssemblyName>
    <RootNamespace>ReadmeSamples</RootNamespace>
    <IsPackable>false</IsPackable>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <WarningsAsErrors>$(WarningsAsErrors);nullable</WarningsAsErrors>
    <ManagePackageVersionsCentrally>false</ManagePackageVersionsCentrally>
    <RestorePackagesWithLockFile>false</RestorePackagesWithLockFile>
    <TreatWarningsAsErrors>false</TreatWarningsAsErrors>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="*.g.cs" />
{preludes}
  </ItemGroup>
{_reference_groups(package_references(smoke_project, package, version))}
</Project>
"""


def readmes(root: str) -> list[str]:
    """The README files with samples: the root README and every package README under src/."""
    found = ["README.md"] if os.path.isfile(os.path.join(root, "README.md")) else []
    found += sorted(os.path.relpath(path, root).replace(os.sep, "/")
                    for path in glob.glob(os.path.join(root, "src", "*", "README.md")))
    return found


def all_samples(root: str) -> 'tuple[list[Sample], int]':
    """The compiled samples of every README, and the number of opted-out blocks."""
    samples, skipped = [], 0
    for readme in readmes(root):
        path = os.path.abspath(os.path.join(root, readme))
        with open(path, encoding="utf-8-sig") as handle:
            found, opted_out = samples_of(readme, handle.read(), path.replace(os.sep, "/"))
        samples += found
        skipped += opted_out
    return samples, skipped


def smoke_tests(package: str, projects: str) -> dict[str, str]:
    """The target frameworks of the smoke test of each test framework, from a line per project."""
    tests = {}
    for line in projects.splitlines():
        name, _, frameworks = line.strip().partition(" ")
        framework = name[len(package) + 1:-len(SMOKE_SUFFIX)]
        if name != f"{package}.{framework}{SMOKE_SUFFIX}" or not framework or not frameworks:
            raise ValueError(f"'{line}' is no smoke test project of {package} with its target frameworks")
        tests[framework] = frameworks
    if not tests:
        raise ValueError("no smoke test project")
    return tests


def write(root: str, package: str, version: str, tests: dict[str, str]) -> 'tuple[dict[str, int], int]':
    """Writes the projects; returns the number of samples that compile in each test framework, and of opted-out blocks."""
    samples, skipped = all_samples(root)
    output = os.path.join(root, OUTPUT)
    shutil.rmtree(output, ignore_errors=True)
    counts = {}
    for framework, target_frameworks in tests.items():
        name = f"{package}.{framework}{SMOKE_SUFFIX}"
        smoke = os.path.join(root, "tests", name)
        chosen = [sample for sample in samples if sample.compiles_in(framework, tests)]
        counts[framework] = len(chosen)
        attributes: set[tuple] = set()
        files = {f"Sample{number:03}.g.cs": render(sample, number, attributes) for number, sample in enumerate(chosen, 1)}
        files["Prelude.g.cs"] = "// <auto-generated/>\nnamespace ReadmeSamples\n{\npublic partial class Prelude\n{\n}\n}\n"
        files["ReadmeSamples.csproj"] = project(ET.parse(os.path.join(smoke, f"{name}.csproj")).getroot(), package, version,
                                                target_frameworks, framework)
        folder = os.path.join(output, framework)
        os.makedirs(folder)
        for file_name, text in files.items():
            with open(os.path.join(folder, file_name), "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        # One for all: the smoke tests have the same one, a family template, and its relative paths count from tests/<folder>.
        shutil.copyfile(os.path.join(smoke, "NuGet.config"), os.path.join(output, "NuGet.config"))
    return counts, skipped


def main(argv: list[str]) -> int:
    if len(argv) not in (4, 5):
        print("usage: readme_samples.py <package> <version> <projects> [<repo root>]")
        return 2
    try:
        tests = smoke_tests(argv[1], argv[3])
    except ValueError as error:
        print(f"readme_samples.py: {error}")
        return 2
    try:
        counts, skipped = write(argv[4] if len(argv) == 5 else ".", argv[1], argv[2], tests)
    except UnclosedFence as error:
        print(f"FAIL {error}")
        return UNCLOSED_FENCE_EXIT
    written = ", ".join(f"{count} for {framework}" for framework, count in counts.items())
    print(f"README samples written to {OUTPUT}: {written}; {skipped} block(s) marked {OPT_OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
