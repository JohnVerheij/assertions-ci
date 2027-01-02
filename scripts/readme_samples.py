#!/usr/bin/env python3
"""Turns the C# samples of a package repository's READMEs into a project that compiles them against the packed packages.

Usage: readme_samples.py <package> <version> <projects> [<repo root>]

<projects> has a line per smoke test project: its name (<Package>.<test framework>.SmokeTest) and its target frameworks. For
each it writes tests/.readme-samples/<test framework>/ (not committed): ReadmeSamples.csproj with the SDK, the package
references (with their conditions on the target framework and the native publish), OutputType and EnableNUnitRunner of the
smoke test project, the packages of this repository at the packed version, implicit usings and nullable reference types on, as
in a consumer's project; and per target framework one generated file per sample. The NuGet.config of the smoke tests goes to
tests/.readme-samples/.
`dotnet build` on a project then compiles every sample with the analyzers of the packages, which skip generated code, so the
files do not count as that, with their default settings: the .editorconfig, the .globalconfig and the NoWarn of the repository
do not count. A nullable warning is an error, and so is the use of something obsolete (CS0612 and CS0618).
The conventions:
- a fenced block whose info string starts with csharp, cs or c# is a sample; `csharp no-compile` opts a block out
  (pseudo code, a deliberately wrong example, an excerpt that cannot stand on its own), and a block inside a block quote
  is no sample (a quote is an aside, such as an example of a mistake);
- a sample compiles in the project of every test framework. `csharp NUnit` compiles in that of NUnit only, and more names,
  as in `csharp MSTest NUnit`, in those of each. The name is the one in the name of the smoke test project, in any case;
- a sample may mix what a consumer writes in different places: its leading using and preprocessor directives go to the
  top of the file, each top-level type (with its attributes) or namespace into the sample's namespace, each member
  declaration (one that starts with an attribute, an access modifier or readonly) into a class, and every other line, in
  order, into the body of an async method of that class. A line inside an open string, comment, bracket, or an
  unfinished statement or declaration stays with the line before it, and so does one that no statement starts with, such
  as `= 1;`. A sample with a file-scoped namespace compiles as a file of its own, its namespace prefixed with the
  sample's (so two samples may declare the same types);
- an #if can stand anywhere: the file of a target framework has only the lines that compile there, in a Release build;
- the samples of a test framework are one assembly, so an assembly attribute that an earlier sample has is left out, and
  a using that only this attribute misses shows in the first of those samples only. Comments and spaces do not count,
  but the same text is another attribute when a name in it is another using alias, or a type that only one of the
  samples declares. A global using holds for all samples, unless it names what its own sample declares, and an alias
  that is a global one of another sample is left out. An alias with another target than that one goes into the namespace,
  and the assembly attributes, which stand above it, get that alias by another name;
- at the top of the file, a type or a namespace that the sample or the prelude declares gets its full name, as the sample
  compiles in a namespace of its own (csharp_names.py). A package can have the namespace too, so such a using directive
  names both, and Namespaces.cs declares it for when no package does;
- a #nullable or #pragma warning holds for what stands after it in the sample, also where that goes to another place;
- tests/ReadmeSamples.Prelude.cs, when present, declares what samples use without declaring it themselves: types in
  namespace ReadmeSamples, and members of `public partial class Prelude` there, which every wrapping class derives from;
  tests/ReadmeSamples.Prelude.<test framework>.cs does so for one test framework;
- #line directives map every part back to its README line, so a compiler error names the README line.

Exit codes: 0 when the project is written, 2 for wrong arguments or a smoke test project with something that the samples
can't take over (an import of an SDK, which it has to name, or a package reference that changes another one), and 3 when
a README has a code block that no fence closes. The workflow fails on 3 in every mode: GitHub and nuget.org would render
the rest of that README, or of the list item or block quote that ends the block, as code.
"""
import glob
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from xml.sax.saxutils import escape, quoteattr

import csharp_conditions
import csharp_names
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
# The class around the members and statements of a sample: a name that no sample has.
WRAPPER = "__ReadmeSample"
LANGUAGES = ("csharp", "cs", "c#")
OPT_OUT = "no-compile"
# The exit code for a README code block that no fence closes; package-ci.yml fails on it in report mode too.
UNCLOSED_FENCE_EXIT = 3
DIRECTIVE_RE = re.compile(r"^\s*#")
# The directives that hold until another one.
STATE_RE = re.compile(r"^#\s*(nullable|pragma\s+warning)\b")
# What no statement or declaration starts with: the line goes on with the one before it, as in the value of a property. In an
# expression, a brace follows with or switch: `with = 1;` is about a variable, and `switch (x)` a statement.
GOES_ON_RE = re.compile(r"[=.,?:;|&^%<>]|(with|switch)\b(?=\s*(?:\{|$))")
# record and union are names too, so the name of the type has to follow; delegate* is the type of a pointer.
TYPE_RE = re.compile(r"^((public|internal|private|protected|file|sealed|static|abstract|closed|partial|readonly|ref|unsafe|new)\s+)*"
                     r"((class|struct|interface|enum|namespace)\b|delegate\b(?!\s*\*)|(record|union)(?=\s+[@\w]))")
# An access modifier, or readonly (never the start of a statement): a field, property, method or constructor.
MEMBER_RE = re.compile(r"^(public|private|protected|internal|static\s+readonly|readonly)\b")
ASSEMBLY_ATTRIBUTE_RE = re.compile(r"^\[\s*(assembly|module)\s*:")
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
    code after the attributes that it starts with (both without literals and comments), which together tell whether the part
    has ended. `brackets` is how many brackets of those attributes are open, and `nesting` how many of the whole part. `state`
    has the #nullable and #pragma warning directives before the part, when the sample has any that do not stand at its top:
    the parts change places."""

    def __init__(self, kind: str, start: int, lines: Iterable[str] = ()):
        self.kind = kind
        self.start = start
        self.lines = list(lines)
        self.numbers = list(range(start, start + len(self.lines)))
        self.last_code = ""
        self.declaration = ""
        self.brackets = 0
        self.nesting = 0
        self.state: list[str] = []

    def add(self, index: int, line: str, code: str) -> None:
        self.numbers.append(index)
        self.lines.append(line)
        if not code or code.startswith("#"):
            return
        self.last_code = code
        self.nesting += _nesting(code)
        while code and not self.declaration and (self.brackets or code.startswith("[")):
            length, self.brackets = _attribute_end(code, self.brackets)
            code = code[length:].strip()
        self.declaration = f"{self.declaration} {code}".strip()
        if self.kind == "member" and TYPE_RE.match(self.declaration):
            self.kind = "type"

    def is_open(self) -> bool:
        """Whether the next line belongs to this part whatever it starts with: a part with an open bracket, a declaration with
        only attributes so far, or any part whose last line of code ends in neither ; nor } (a call chain, an assignment, an
        argument list). An attribute of the assembly belongs to no declaration: it ends with its last bracket."""
        if self.nesting > 0 or self.kind == "assembly":
            return self.nesting > 0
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


def _attribute_end(code: str, depth: int) -> 'tuple[int, int]':
    """Where the attribute ends in a line, which starts inside `depth` of its brackets, and how many are open after that."""
    for match in re.finditer(r"[\[\]]", code):
        depth += 1 if match.group() == "[" else -1
        if depth == 0:
            return match.end(), 0
    return len(code), depth


def _pieces(sample: Sample, first: int, column: int) -> 'Iterator[tuple[int, str, str]]':
    """Each line from a place in the sample: its index, its text, and its code with a quote for each character of a literal. What
    follows an assembly attribute on its line is a piece of its own at the same column: the attribute is for the file, the
    rest for the sample."""
    depth, start = 0, column
    masks = csharp_text.masked("\n".join(sample.lines)).split("\n")
    for index, (line, masked) in list(enumerate(zip(sample.lines, masks)))[first:]:
        while not DIRECTIVE_RE.match(masked) and (depth or ASSEMBLY_ATTRIBUTE_RE.match(masked[start:].strip())):
            length, depth = _attribute_end(masked[start:], depth)
            if not masked[start + length:].strip():
                break
            yield index, " " * start + line[start:start + length], masked[start:start + length].strip()
            start += length
        yield index, " " * start + line[start:], masked[start:].strip()
        start = 0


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


def _starts(code: str, last: 'str | None') -> 'str | None':
    """The kind of the part that a line of code starts after one of the kind `last`, or None for a line that starts none."""
    if not code:
        return None
    kind = "file" if FILE_SCOPED_NAMESPACE_RE.match(code) else _declaration_kind(code) or "statements"
    return None if kind == last == "statements" else kind


def _set_state(directives: 'list[tuple[int, str]]', parts: list[Part]) -> None:
    """Gives each part the directives that hold for it, when the sample has one that does not stand at its top. In a file-scoped
    namespace, which keeps its place, they are where they were."""
    found = [(index, code) for index, code in directives if STATE_RE.match(code)]
    if parts and any(parts[0].start < index and (parts[-1].kind != "file" or index < parts[-1].start) for index, _ in found):
        for part in parts:
            part.state = ["#nullable restore", "#pragma warning restore", *(code for index, code in found if index < part.start)]


def parts_of(sample: Sample) -> 'tuple[list[csharp_names.Leading], list[Part]]':
    """The leading using and preprocessor directives, and the parts. A file-scoped namespace with all that follows it is the
    last one, of the kind file: only assembly attributes can stand before it."""
    text = "\n".join(sample.lines)
    leading, end = csharp_names.leading(text, csharp_text.masked(text))
    pieces = list(_pieces(sample, text.count("\n", 0, end), end - text.rfind("\n", 0, end) - 1))
    parts: list[Part] = []
    for index, line, code in pieces:
        last = parts[-1].kind if parts else None
        if not parts or not (code.startswith("#") or parts[-1].is_open() or GOES_ON_RE.match(code)):
            kind = _starts(code, last)
            if kind == "file":
                parts.append(Part(kind, index, [line, *sample.lines[index + 1:]]))
                break
            if kind:
                parts.append(Part(kind, index))
            elif last != "statements":
                continue
        parts[-1].add(index, line, code)
    _set_state([*((directive.line, directive.text) for directive in leading), *((index, code) for index, _, code in pieces)], parts)
    return leading, parts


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
    """The lines of a part, after the directives that hold for it. The lines that were left out are empty."""
    lines = []
    for previous, number, line in zip([part.numbers[0], *part.numbers], part.numbers, part.lines):
        lines += [""] * (number - previous - 1) + [line]
    return [*part.state, _line(sample, part.numbers[0]), *lines, "#line default"]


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


def _declared(parts: list[Part]) -> csharp_names.Declared:
    return csharp_names.Declared(csharp_text.masked("\n".join(part.lines), directives=False) for part in parts if part.kind in ("type", "file"))


class Assembly:
    """What the samples of a project have in common, as they are one assembly: the assembly attributes so far, the global using
    aliases, each with its target and the number of the first sample that has one with its name (0 for a prelude), the types of
    the preludes, and the namespaces of samples that a using directive names."""

    def __init__(self, samples: Iterable[Sample] = (), preludes: Iterable[Sample] = ()):
        self.attributes: set[tuple] = set()
        self.namespaces: set[str] = set()
        self.aliases: dict[str, tuple[str, int]] = {}
        preludes = list(preludes)
        self.prelude = _declared([part for prelude in preludes for part in parts_of(prelude)[1]]).under("ReadmeSamples")
        for number, sample in [*((0, prelude) for prelude in preludes), *enumerate(samples, 1)]:
            leading, parts = parts_of(sample)
            declared = _declared(parts)
            for directive in leading:
                # A prelude compiles as it is, so all of its aliases are global ones.
                if directive.alias and (directive.holds_for_all(declared) or directive.is_global and number == 0):
                    name, target = directive.same_alias([(self.prelude, "ReadmeSamples")])
                    self.aliases.setdefault(name, (target, number))

    def alias_of_another(self, name: str, number: int) -> 'str | None':
        """The target of the global alias with a name, when it is one of a prelude or of another sample than this one."""
        target, owner = self.aliases.get(name, (None, number))
        return None if owner == number else target

    def namespaces_file(self) -> str:
        """A file that declares these namespaces, as the using directive can only name a namespace that exists."""
        return "".join(["// The namespaces of the samples that a using directive names, as a package can have them too.\n",
                        *(f"namespace {name} {{ }}\n" for name in sorted(self.namespaces))])


def _with_attributes(number: int, leading: 'list[csharp_names.Leading]', parts: list[Part],
                     scopes: 'list[tuple[csharp_names.Declared, str]]', assembly: Assembly) -> list[Part]:
    """The parts with full names in the assembly attributes, and without the attributes that an earlier sample has. The same
    text is another attribute when a name in it is another alias, or a type that only one of the samples declares. An alias of
    the sample goes by its name for attributes when another sample has a global one with its name."""
    own_aliases = dict(directive.same_alias(scopes) for directive in leading if directive.alias)
    aliases = {name: target for name, (target, _) in assembly.aliases.items()} | own_aliases
    renamed = [name for name, target in own_aliases.items() if assembly.alias_of_another(name, number) not in (None, target)]
    kept, own = [], set()
    for part in parts:
        if part.kind == "assembly":
            text = "\n".join(part.lines)
            code = csharp_text.masked(text, directives=False, holes=True)
            lines = [line for line, without in zip(part.lines, _codes(part.lines)) if not DIRECTIVE_RE.match(without)]
            own.add(attribute := (_attribute_text(lines), csharp_names.declared_names(code, scopes),
                                  frozenset(alias for alias in aliases.items() if csharp_names.alias_places(code, alias[0]))))
            if attribute in assembly.attributes:
                continue
            text = csharp_names.with_prefix(text, code, renamed, WRAPPER)
            part.lines = csharp_names.full_names(text, csharp_text.masked(text, directives=False), scopes).split("\n")
        kept.append(part)
    assembly.attributes |= own
    return kept


def _moved(sample: Sample, leading: 'list[csharp_names.Leading]', directive: csharp_names.Leading, text: str) -> list[str]:
    """A using directive for another place, where the #nullable and #pragma warning directives hold that stand before it in the
    sample. After it, those of the whole top hold again."""
    states = [(item.line, item.text) for item in leading if STATE_RE.match(item.text)]
    if not states:
        return [_line(sample, directive.line), text]
    reset = ["#nullable restore", "#pragma warning restore"]
    return [*reset, *(state for line, state in states if line < directive.line), _line(sample, directive.line), text, "#line default",
            *reset, *(state for _, state in states)]


def _top(sample: Sample, number: int, leading: 'list[csharp_names.Leading]', parts: list[Part],
         scopes: 'list[tuple[csharp_names.Declared, str]]', assembly: Assembly) -> 'tuple[list[str], list[str]]':
    """The directives for the top of the file, with full names for what the sample declares, and the ones for the top of its
    namespace. An alias that is a global one of another sample is left out. When the other one has another target, the alias goes
    into the namespace, where it comes first, and stands at the top by another name for the assembly attributes. That one and a
    global using that is for this sample only come last, as C# wants the global ones first."""
    first, last, inside = [], [], []
    for directive in leading:
        name, target = directive.same_alias(scopes)
        other = assembly.alias_of_another(name, number)
        if other == target:
            continue
        text, namespace = directive.with_full_names(scopes)
        assembly.namespaces.update([namespace] if namespace else [])
        if other:
            text = text.removeprefix("global ")
            inside += _moved(sample, leading, directive, text)
            if any(part.kind == "assembly" for part in parts):
                last += _moved(sample, leading, directive, directive.with_prefix(text, WRAPPER))
        elif directive.holds_for_all(scopes[0][0]):
            first += [_line(sample, directive.line), text]
        elif directive.is_global:
            last += _moved(sample, leading, directive, text)
        else:
            first += [_line(sample, directive.line), text]
    return [*first, *last, *["#line default"] * bool(first or last)], [*inside, *["#line default"] * bool(inside)]


def _usings_for_attributes(parts: list[Part], scopes: 'list[tuple[csharp_names.Declared, str]]') -> list[str]:
    """The using directives for the names in assembly attributes that stay as they are: the one of an attribute, as in
    [Category(Category.Slow)], and the names in an interpolated string, where a full name does not fit."""
    if not any(part.kind == "assembly" for part in parts):
        return []
    return [f"using global::{scope};" for declared, scope in scopes if any("." not in name for name in declared.types)]


def _file(sample: Sample, namespace: str, part: Part, usings: list[str]) -> list[str]:
    """The lines of a file-scoped namespace, which gets the name of the sample's namespace in front, with these using directives
    at its top."""
    match = FILE_SCOPED_NAMESPACE_RE.match(part.lines[0])
    start, rest = f"{match.group(1)}namespace {namespace}.{match.group(2)};", part.lines[0][match.end():]
    part.lines[0] = " " * match.end() + rest if usings else start + rest
    return [*([_line(sample, part.numbers[0]), start, *usings] if usings else []), *_emit(sample, part)]


def render(sample: Sample, number: int, assembly: 'Assembly | None' = None) -> str:
    """The generated C# file of one sample for its symbols, in the assembly with the samples before it."""
    assembly = assembly or Assembly()
    namespace = f"ReadmeSamples.Sample{number:03}"
    leading, parts = parts_of(sample)
    scopes = [(_declared(parts), namespace), (assembly.prelude, "ReadmeSamples")]
    parts = _with_attributes(number, leading, parts, scopes, assembly)
    kinds = {kind: [line for part in parts if part.kind == kind for line in _emit(sample, part)]
             for kind in ("assembly", "type", "member", "statements")}
    top, usings = _top(sample, number, leading, parts, scopes, assembly)
    out = [f"// Sample {number} of {sample.readme}, written by readme_samples.py.", *_checked_symbols(sample),
           *top, *_usings_for_attributes(parts, scopes), *kinds["assembly"]]
    if parts and parts[-1].kind == "file":
        return "\n".join([*out, *_file(sample, namespace, parts[-1], usings)]) + "\n"
    out += [f"namespace {namespace}", "{", *usings, *kinds["type"]]
    if kinds["member"] or kinds["statements"]:
        out += [f"public partial class {WRAPPER} : global::ReadmeSamples.Prelude", "{", *kinds["member"]]
        if kinds["statements"]:
            out += [f"public async global::System.Threading.Tasks.Task {WRAPPER}Async()", "{", *kinds["statements"], "}"]
        out += ["}"]
    return "\n".join([*out, "}"]) + "\n"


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
    publish, and MSBuild then leaves out what only that needs. Raises ValueError for a reference that only changes another one."""
    references = []
    for group in smoke_project.iter("ItemGroup"):
        group_condition = _shared_condition(group.get("Condition"))
        for item in group.findall("PackageReference"):
            name = item.get("Include")
            if not name:
                raise ValueError("it updates or removes a package reference, which the samples can't take over")
            condition = _both(group_condition, _shared_condition(item.get("Condition")))
            own = name == package or name.startswith(f"{package}.")
            references.append((condition, name, version if own else item.get("Version") or item.findtext("Version", "")))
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
    """The generated project file for one test framework. Raises ValueError for a smoke project with something that the samples
    can't take over."""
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
    <WarningsAsErrors>$(WarningsAsErrors);nullable;CS0612;CS0618</WarningsAsErrors>
    <ManagePackageVersionsCentrally>false</ManagePackageVersionsCentrally>
    <RestorePackagesWithLockFile>false</RestorePackagesWithLockFile>
    <TreatWarningsAsErrors>false</TreatWarningsAsErrors>
    <AnalysisLevel>latest</AnalysisLevel>
    <NoWarn>1701;1702</NoWarn>
    <DiscoverGlobalAnalyzerConfigFiles>false</DiscoverGlobalAnalyzerConfigFiles>
    <EnforceCodeStyleInBuild>false</EnforceCodeStyleInBuild>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="*.cs" />
    <Compile Include="./$(TargetFramework)/*.cs" />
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


def preludes_of(root: str, framework: str) -> list[Sample]:
    """The prelude files for a test framework that the repository has, read as samples."""
    found = []
    for name in (f"{PRELUDE}.cs", f"{PRELUDE}.{framework}.cs"):
        path = os.path.join(root, "tests", name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8-sig") as handle:
                found.append(Sample(name, 1, handle.read().splitlines()))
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
        preludes = preludes_of(root, framework)
        files = {}
        for target_framework in target_frameworks.split():
            symbols = symbols_of(target_framework)
            compiled = [sample.with_symbols(symbols) for sample in chosen]
            assembly = Assembly(compiled, [prelude.with_symbols(symbols) for prelude in preludes])
            for number, sample in enumerate(compiled, 1):
                files[f"{target_framework}/Sample{number:03}.cs"] = render(sample, number, assembly)
            files[f"{target_framework}/Namespaces.cs"] = assembly.namespaces_file()
        files["Prelude.cs"] = "namespace ReadmeSamples\n{\npublic partial class Prelude\n{\n}\n}\n"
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
    with open(os.path.join(output, ".editorconfig"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("root = true\n")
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
