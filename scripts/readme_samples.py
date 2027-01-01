#!/usr/bin/env python3
"""Turns the C# samples of a package repository's READMEs into a project that compiles them against the packed packages.

Usage: readme_samples.py <package> <version> <projects> [<repo root>]

<projects> has a line per smoke test project: its name (<Package>.<test framework>.SmokeTest) and its target frameworks. For
each it writes tests/.readme-samples/<test framework>/ (not committed): ReadmeSamples.csproj with the SDK, the package
references (with their conditions on the target framework and the native publish), OutputType and EnableNUnitRunner of the
smoke test project, the packages of this repository at the packed version, implicit usings and nullable reference types on, as
in a consumer's project; and per target framework one generated file per sample. The NuGet.config of the smoke tests goes to
tests/.readme-samples/.
`dotnet build` on a project then compiles every sample, and a nullable warning in one is an error.
The conventions:
- a fenced block whose info string starts with csharp, cs or c# is a sample; `csharp no-compile` opts a block out
  (pseudo code, a deliberately wrong example, an excerpt that cannot stand on its own), and a block inside a block quote
  is no sample (a quote is an aside, such as an example of a mistake);
- a sample compiles in the project of every test framework. `csharp NUnit` compiles in that of NUnit only, and more names,
  as in `csharp MSTest NUnit`, in those of each. The name is the one in the name of the smoke test project, in any case;
- a sample may mix what a consumer writes in different places: its leading using and preprocessor directives go to the
  top of the file, each top-level type (with its attributes) or namespace into the sample's namespace, each member
  declaration (one that starts with an attribute, an access modifier or readonly) into a class, and every other line, in
  order, into the body of an async method of that class. A line inside an open string, comment, bracket, or an unfinished
  statement or declaration stays with the line before it. A sample with a file-scoped namespace compiles as a file of
  its own, its namespace prefixed with the sample's (so two samples may declare the same types);
- an #if can stand anywhere: the file of a target framework has only the lines that compile there, in a Release build;
- the samples of a test framework are one assembly, so an assembly attribute that an earlier sample has is left out, and a
  using that only this attribute misses shows in the first of those samples only. Comments and spaces do not count, but the
  same text with a name that is another using alias is another attribute;
- tests/ReadmeSamples.Prelude.cs, when present, declares what samples use without declaring it themselves: types in
  namespace ReadmeSamples, and members of `public partial class Prelude` there, which every wrapping class derives from;
  tests/ReadmeSamples.Prelude.<test framework>.cs does so for one test framework;
- #line directives map every part back to its README line, so a compiler error names the README line.

Exit codes: 0 when the project is written, 2 for wrong arguments or a smoke test project that imports an SDK (the samples
would not get it as the smoke test does, so it has to name the SDK), and 3 when a README has a code block that no fence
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
from collections.abc import Iterable, Iterator
from xml.sax.saxutils import escape, quoteattr

import csharp_conditions
import csharp_text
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
DIRECTIVE_RE = re.compile(r"^\s*#")
TYPE_RE = re.compile(r"^((public|internal|private|protected|file|sealed|static|abstract|partial|readonly|ref|unsafe|new)"
                     r"\s+)*(class|record|struct|interface|enum|namespace|delegate)\b")
# An access modifier, or readonly (never the start of a statement): a field, property, method or constructor.
MEMBER_RE = re.compile(r"^(public|private|protected|internal|static\s+readonly|readonly)\b")
ASSEMBLY_ATTRIBUTE_RE = re.compile(r"^\[\s*(assembly|module)\s*:")
# A brace, or a namespace with its name.
NAMESPACE_RE = re.compile(r"[{}]|(?<![\w.@])namespace\s+([\w.@]+)")
FILE_SCOPED_NAMESPACE_RE = re.compile(r"^(\s*)namespace\s+([\w.@]+)\s*;")
DOTNET_RE = re.compile(r"net(\d+)\.0(?:-|$)")
# What the .NET SDK defines for every version of .NET 5 or later, in a Release build.
DOTNET_SYMBOLS = ("NET", "NETCOREAPP", *(f"NETCOREAPP{version}_OR_GREATER" for version in "1_0 1_1 2_0 2_1 2_2 3_0 3_1".split()))
BUILD_SYMBOLS = ("RELEASE", "TRACE")


class UnclosedFence(ValueError):
    """A fenced code block that no fence closes: GitHub and nuget.org render the rest of the README as code."""


class Sample:
    """One C# block of a README, as the compiler reads it with a set of symbols: its file, the README line of its first line,
    and its lines, in which what an #if leaves out, a #region and a /* comment */ are blank, as their lines can end up in
    different places. `code` has the lines without comments and literals, `used` the symbols that its conditions use, `source`
    is the path the #line directives name (absolute in the generated project, so an error points at the README itself), and
    `words` the rest of its info string in lower case, which can name test frameworks."""

    def __init__(self, readme: str, first_line: int, lines: list[str], source: 'str | None' = None,
                 words: Iterable[str] = (), symbols: Iterable[str] = ()):
        self.readme = readme
        self.first_line = first_line
        self.written = lines
        self.symbols = frozenset(symbols)
        compiled, self.used = csharp_conditions.resolve("\n".join(lines), self.symbols)
        self.lines = _blanked(compiled)
        self.code = _codes(self.lines)
        self.source = source or readme
        self.words = frozenset(word.lower() for word in words)

    def with_symbols(self, symbols: Iterable[str]) -> 'Sample':
        """The same block with other symbols."""
        return Sample(self.readme, self.first_line, self.written, self.source, self.words, symbols)

    def compiles_in(self, framework: str, frameworks: Iterable[str]) -> bool:
        """Whether the sample belongs to a test framework: it names that one, or none of all the frameworks."""
        named = self.words & {name.lower() for name in frameworks}
        return not named or framework.lower() in named


class Part:
    """A run of sample lines that compiles in one place: a type, a member or statements. `numbers` has the index of each line
    in the sample, as a comment between two lines can be left out. `last_code` is its last line of code and `declaration` its
    code after the attributes that it starts with (both without literals and comments), which together tell whether the part has
    ended. `brackets` is how many brackets of those attributes are open."""

    def __init__(self, kind: str, start: int, lines: Iterable[str] = ()):
        self.kind = kind
        self.start = start
        self.lines = list(lines)
        self.numbers = list(range(start, start + len(self.lines)))
        self.last_code = ""
        self.declaration = ""
        self.brackets = 0

    def cut(self, index: int, kind: str) -> 'Part':
        """Takes the lines from an index on away, as a part of their own."""
        rest = Part(kind, self.numbers[index])
        rest.lines, self.lines = self.lines[index:], self.lines[:index]
        rest.numbers, self.numbers = self.numbers[index:], self.numbers[:index]
        return rest

    def add(self, index: int, line: str, code: str) -> None:
        self.numbers.append(index)
        self.lines.append(line)
        if not code or code.startswith("#"):
            return
        self.last_code = code
        while code and not self.declaration and (self.brackets or code.startswith("[")):
            length, self.brackets = _attribute_end(code, self.brackets)
            code = code[length:].strip()
        self.declaration = f"{self.declaration} {code}".strip()
        if self.kind == "member" and TYPE_RE.match(self.declaration):
            self.kind = "type"

    def is_open(self) -> bool:
        """Whether the next line belongs to this part whatever it starts with: a declaration with only attributes so far,
        or any part whose last line of code ends in neither ; nor } (a call chain, an assignment, an argument list). An
        attribute of the assembly belongs to no declaration: it ends with its last bracket."""
        if self.kind == "assembly":
            return False
        if self.kind != "statements" and not self.declaration:
            return True
        return bool(self.last_code) and not self.last_code.endswith((";", "}"))


def _kinds(lines: Iterable[str]) -> 'list[tuple[str, str]]':
    """The characters of the lines, with a line break between two of them, each with its kind."""
    text = "\n".join(lines)
    return list(zip(text, csharp_text.kinds(text)))


def _codes(lines: Iterable[str]) -> list[str]:
    """The code of each line, without comments and literals: a directive or a namespace in one of those is none."""
    return "".join(character for character, kind in _kinds(lines) if kind == csharp_text.CODE or character == "\n").split("\n")


def _blanked(lines: Iterable[str]) -> list[str]:
    """The lines with spaces for every /* comment */, so that the code around one keeps its column. A line with a comment in
    front of its # stays: that is no directive, and it has to reach the compiler as it is."""
    blank = "".join(" " if kind == csharp_text.BLOCK_COMMENT and character != "\n" else character for character, kind in _kinds(lines))
    return [line if DIRECTIVE_RE.match(code) and not DIRECTIVE_RE.match(line) else without
            for line, code, without in zip(lines, _codes(lines), blank.split("\n"))]


def _in_literal(lines: Iterable[str]) -> list[bool]:
    """Whether each line starts inside a literal, which the line before it opened."""
    return [False, *(kind == csharp_text.LITERAL for character, kind in _kinds(lines) if character == "\n")]


def _attribute_end(code: str, depth: int) -> 'tuple[int, int]':
    """Where the attribute ends in a line, which starts inside `depth` of its brackets, and how many are open after that."""
    for match in re.finditer(r"[\[\]]", code):
        depth += 1 if match.group() == "[" else -1
        if depth == 0:
            return match.end(), 0
    return len(code), depth


def _pieces(sample: Sample) -> 'Iterator[tuple[int, str, str, bool]]':
    """Each line of the sample: its index, its text, its code and whether it starts inside a literal. What follows an assembly
    attribute on its line is a piece of its own at the same column: the attribute is for the file, the rest for the sample."""
    text = "".join(character if kind == csharp_text.CODE or character == "\n" else "\0" for character, kind in _kinds(sample.lines))
    depth = 0
    for index, (line, masked, in_literal) in enumerate(zip(sample.lines, text.split("\n"), _in_literal(sample.lines))):
        start = 0
        while not DIRECTIVE_RE.match(masked) and (depth or ASSEMBLY_ATTRIBUTE_RE.match(masked[start:].strip("\0 \t"))):
            length, depth = _attribute_end(masked[start:], depth)
            if not masked[start + length:].strip("\0 \t"):
                break
            yield index, " " * start + line[start:start + length], masked[start:start + length].replace("\0", ""), in_literal
            start, in_literal = start + length, False
        yield index, " " * start + line[start:], masked[start:].replace("\0", ""), in_literal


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


def parts_of(sample: Sample) -> 'tuple[list[tuple[int, str]], list[Part]]':
    """The leading using and preprocessor directives, and the parts. A file-scoped namespace with all that follows it is the
    last one, of the kind file: only assembly attributes can stand before it."""
    usings: 'list[tuple[int, str]]' = []
    parts: list[Part] = []
    current: 'Part | None' = None
    nesting, leading = 0, True
    for index, line, code, in_literal in _pieces(sample):
        stripped = code.strip()
        directive = stripped.startswith("#")
        continues = in_literal or nesting > 0 or (current is not None and current.is_open())
        if leading and (directive or USING_RE.match(line)):
            usings.append((index, line.strip()))
            continue
        leading = leading and not stripped
        continues = continues or (directive and current is not None)
        if not continues and stripped and FILE_SCOPED_NAMESPACE_RE.match(stripped):
            return usings, [*parts, Part("file", index, [line, *sample.lines[index + 1:]])]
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
        current.add(index, line, stripped)
        nesting += 0 if directive else _nesting(stripped)
    return usings, parts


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
    """The lines of a part. The ones that were left out are empty."""
    lines = []
    for previous, number, line in zip([part.numbers[0], *part.numbers], part.numbers, part.lines):
        lines += [""] * (number - previous - 1) + [line]
    return [_line(sample, part.numbers[0]), *lines, "#line default"]


def symbols_of(target_framework: str) -> set[str]:
    """The symbols that the .NET SDK defines for a target framework in a Release build. `_checked_symbols` has the compiler
    check the ones that a sample uses, as a project can define more."""
    match = DOTNET_RE.match(target_framework)
    if not match:
        return set(BUILD_SYMBOLS)
    version = int(match.group(1))
    return {*BUILD_SYMBOLS, *DOTNET_SYMBOLS, f"NET{version}_0", *(f"NET{number}_0_OR_GREATER" for number in range(5, version + 1))}


def _checked_symbols(sample: Sample) -> list[str]:
    """An error for a symbol that a condition of the sample uses and that the project does not have as the sample was read with."""
    out = []
    for symbol, index in sample.used.items():
        defined = symbol in sample.symbols
        # The #error gets the line of the condition, so the line before it is the one of the #line directive.
        out += [_line(sample, index - 1), f"#if {'!' if defined else ''}{symbol}",
                f"#error The check of the README samples takes {symbol} as {'defined' if defined else 'not defined'}, unlike this project",
                "#endif", "#line default"]
    return out


def _attribute_text(lines: list[str]) -> str:
    """The text of an attribute without comments, and without spaces and line breaks outside its literals."""
    return "".join(character for character, kind in _kinds(lines)
                   if kind == csharp_text.LITERAL or kind == csharp_text.CODE and not character.isspace())


def _without_repeated(sample: Sample, usings: 'list[tuple[int, str]]', parts: list[Part], seen: set[tuple]) -> list[Part]:
    """The parts without the assembly attributes in `seen`, those of earlier samples, to which it adds the ones of this sample.
    The same text is another attribute when a name in it is another alias. The directives after an attribute stay: a #nullable
    holds for what follows."""
    aliases = [match.groups() for _, line in usings if (match := ALIAS_RE.match(line))]
    kept, own = [], set()
    for part in parts:
        if part.kind == "assembly":
            codes = _codes(part.lines)
            end = len(codes) - sum(1 for _ in itertools.takewhile(lambda code: code.lstrip().startswith("#"), reversed(codes)))
            words = set(re.findall(r"\w+", " ".join(codes[:end])))
            used = tuple((name, "".join(target.split())) for name, target in aliases
                         if words & {name, name.removesuffix("Attribute")})
            attribute = (_attribute_text(part.lines[:end]), used)
            own.add(attribute)
            if attribute in seen:
                if end == len(part.lines):
                    continue
                part = part.cut(end, part.kind)
        kept.append(part)
    seen |= own
    return kept


def _outer_namespaces(lines: Iterable[str]) -> list[str]:
    """The names of the namespaces in the lines that stand in no other one: the name of a nested one means nothing to an assembly
    attribute."""
    names, depth = [], 0
    for match in NAMESPACE_RE.finditer("\n".join(code for code in _codes(lines) if not DIRECTIVE_RE.match(code))):
        if not match.group(1):
            depth += 1 if match.group() == "{" else -1
        elif depth == 0:
            names.append(match.group(1))
    return names


def _usings_of_attributes(namespace: str, parts: list[Part]) -> list[str]:
    """The using directives with which the assembly attributes of a sample find its types. Without a namespace a consumer's types
    are in the global one, and here in that of the sample. A type in a namespace of the sample goes by its full name."""
    text = "\n".join(code for part in parts if part.kind == "assembly" for code in _codes(part.lines)
                     if not DIRECTIVE_RE.match(code))
    if not text:
        return []
    names = [name for part in parts if part.kind in ("type", "file") for name in _outer_namespaces(part.lines)]
    roots = [name.partition(".")[0] for name in names
             if re.search(rf"(?<![\w.]){re.escape(name.replace('@', ''))}\.", text.replace("@", ""))]
    return [f"using {namespace};", *(f"using {root} = {namespace}.{root};" for root in dict.fromkeys(roots))]


def render(sample: Sample, number: int, assembly_attributes: 'set[tuple] | None' = None) -> str:
    """The generated C# file of one sample for its symbols. `assembly_attributes` holds those of the samples before it."""
    usings, parts = parts_of(sample)
    parts = _without_repeated(sample, usings, parts, set() if assembly_attributes is None else assembly_attributes)
    # The compiler turns nullable off in a generated file, whatever the project says.
    out = ["// <auto-generated/>", f"// Sample {number} of {sample.readme}, written by readme_samples.py.",
           "#nullable enable", *_checked_symbols(sample)]
    namespace = f"ReadmeSamples.Sample{number:03}"
    if usings:
        top = Part("usings", usings[0][0])
        for index, line in usings:
            top.add(index, line, line)
        out += _emit(sample, top)
    out += _usings_of_attributes(f"global::{namespace}", parts)
    if parts and parts[-1].kind == "file":
        first = parts[-1].lines[0]
        parts[-1].lines[0] = FILE_SCOPED_NAMESPACE_RE.sub(lambda m: f"{m.group(1)}namespace {namespace}.{m.group(2)};", first, count=1)
        for part in parts:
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


def _sdks(smoke_project: ET.Element) -> 'tuple[str, str]':
    """The Sdk attribute of the generated project and its Sdk elements: those of the smoke project. An import of an SDK is an
    error, as its condition and its place among the properties of the smoke project decide what it does."""
    if any(element.get("Sdk") for element in smoke_project.iter("Import")):
        raise ValueError("it imports an SDK, which the samples can't take over; name the SDK in the Sdk attribute or in an Sdk element")
    elements = smoke_project.findall("Sdk")
    lines = "".join(f"  <Sdk{''.join(f' {name}={quoteattr(value)}' for name, value in element.items())} />\n" for element in elements)
    sdk = smoke_project.get("Sdk") or ("" if elements else DEFAULT_SDK)
    return (f" Sdk={quoteattr(sdk)}" if sdk else ""), lines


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
    """The generated project file for one test framework. Raises ValueError for a smoke project that imports an SDK."""
    preludes = "\n".join(f"""    <Compile Include="../../{name}" Condition="Exists('../../{name}')" />"""
                         for name in (f"{PRELUDE}.cs", f"{PRELUDE}.{framework}.cs"))
    sdk, sdk_elements = _sdks(smoke_project)
    return f"""<Project{sdk}>
  <!-- Generated by readme_samples.py from the smoke test project; compiles the README samples. Not committed. -->
{sdk_elements}  <PropertyGroup>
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
    <Compile Include="./$(TargetFramework)/*.g.cs" />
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
        files = {}
        for target_framework in target_frameworks.split():
            attributes: set[tuple] = set()
            symbols = symbols_of(target_framework)
            for number, sample in enumerate(chosen, 1):
                files[f"{target_framework}/Sample{number:03}.g.cs"] = render(sample.with_symbols(symbols), number, attributes)
        files["Prelude.g.cs"] = "// <auto-generated/>\nnamespace ReadmeSamples\n{\npublic partial class Prelude\n{\n}\n}\n"
        try:
            files["ReadmeSamples.csproj"] = project(ET.parse(os.path.join(smoke, f"{name}.csproj")).getroot(), package, version,
                                                    target_frameworks, framework)
        except ValueError as error:
            raise ValueError(f"tests/{name}/{name}.csproj: {error}") from error
        folder = os.path.join(output, framework)
        for file_name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(folder, file_name)), exist_ok=True)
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
        counts, skipped = write(argv[4] if len(argv) == 5 else ".", argv[1], argv[2], smoke_tests(argv[1], argv[3]))
    except UnclosedFence as error:
        print(f"FAIL {error}")
        return UNCLOSED_FENCE_EXIT
    except ValueError as error:
        print(f"readme_samples.py: {error}")
        return 2
    written = ", ".join(f"{count} for {framework}" for framework, count in counts.items())
    print(f"README samples written to {OUTPUT}: {written}; {skipped} block(s) marked {OPT_OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
