#!/usr/bin/env python3
"""The names in C# code, for readme_samples.py: what the code declares, and full names for what it declares itself.

Each README sample compiles in a namespace of its own, so at the top of its file a using directive or an assembly attribute
finds a type of the sample by its full name only. `code` is always the text of csharp_text.masked(), where comments and
literals are no code.
"""
import itertools
import re
from collections.abc import Iterable, Iterator
from typing import NamedTuple

WORD = r"@?[^\W\d]\w*"
# A name with everything before its last dot. What follows a dot or stands in a longer word is no name of its own.
NAME_RE = re.compile(rf"(?<![\w@.])(?<!::)(?P<root>global\s*::\s*)?(?P<name>{WORD}(?:\s*\.\s*{WORD})*)")
USING = (rf"(?P<global>global\s+)?(?P<using>using\s+(?:(?:unsafe\s+)?(?P<alias>{WORD})\s*=\s*|(?P<static>static\s+(?:unsafe\s+)?)?(?=[\w@]))"
         r"(?P<target>[^;={}]+?)\s*;)")
LEADING_RE = re.compile(rf"\s*(?:(?P<directive>#[^\n]*)|{USING})")
# What starts or ends a scope, or declares something. `record` and `union` are names too, and a constraint can be `class` or
# `struct`, so the name of the type has to follow (`record struct T` is found by its `struct T`). An anonymous method has a
# brace before its first semicolon.
DECLARATION_RE = re.compile(
    rf"[{{}};]|(?<![\w@.])(?:namespace\s+(?P<namespace>{WORD}(?:\s*\.\s*{WORD})*)|delegate\b(?!\s*\*)(?P<delegate>[^{{}};]*);"
    rf"|(?:class|struct|interface|enum|union|record)\s+(?!(?:class|struct|where)\b)(?P<type>{WORD}))")
# A constraint of a delegate: a parameter can have the name `where` too.
CONSTRAINT_RE = re.compile(rf"\bwhere\s+{WORD}\s*:")
DELEGATE_NAME_RE = re.compile(rf"({WORD})\s*(?:<[^<>]*>\s*)?$")
# What stands before the name in a nameof.
NAMEOF_RE = re.compile(r"\bnameof\s*\(\s*@?$")
# The words that can stand before a type. After any other word, a name is the one of a part of a tuple.
BEFORE_TYPE = ("new", "ref", "in", "out", "readonly")
# The keywords of C#: a name only with an @ in front.
KEYWORDS = frozenset(
    """abstract as base bool break byte case catch char checked class const continue decimal default delegate do double else enum
    event explicit extern false finally fixed float for foreach goto if implicit in int interface internal is lock long namespace
    new null object operator out override params private protected public readonly ref return sbyte sealed short sizeof stackalloc
    static string struct switch this throw true try typeof uint ulong unchecked unsafe ushort using virtual void volatile
    while""".split())


def plain(name: str) -> str:
    """A name without spaces, and without the @ that lets a keyword be one: @Order is the same name as Order."""
    return re.sub(r"[\s@]", "", name)


def _and_outer(name: str) -> 'Iterator[str]':
    """The name A.B.C and the ones around it: A, A.B, A.B.C."""
    return itertools.accumulate(name.split("."), "{}.{}".format)


def arity(code: str) -> int:
    """How many type parameters or arguments the code after a name has: none, 1 for <A<B, C>> and <>, 2 for <A, B> and <,>."""
    if not code.lstrip().startswith("<"):
        return 0
    depth, commas = 0, 0
    for character in code:
        depth += (character in "<([") - (character in ">)]")
        commas += character == "," and depth == 1
        if depth == 0 and character in ">)]":
            return commas + 1 if character == ">" else 0
    return 0


class Declared:
    """The full names of the namespaces and the types that code declares: a namespace with the ones around it, and a type with
    the types and the namespaces around it. A type has the numbers of type parameters that it is declared with."""

    def __init__(self, codes: Iterable[str] = ()):
        self.namespaces: set[str] = set()
        self.types: dict[str, set[int]] = {}
        for code in codes:
            self._read(code)

    def _read(self, code: str) -> None:
        # The name of each scope that is open, or None for one that declares no types, such as the body of a method.
        scopes: 'list[str | None]' = [""]
        name: 'str | None' = None
        is_namespace = False
        for match in DECLARATION_RE.finditer(code):
            token = match.group()
            if token == "{":
                scopes.append(name)
            elif token == "}":
                del scopes[max(len(scopes) - 1, 1):]
            elif token == ";" and is_namespace:
                scopes[-1] = name
            found, parameters = match.group("namespace") or match.group("type"), arity(code[match.end():])
            if match.group("delegate"):
                found, parameters = _delegate(match.group("delegate"))
            name = f"{scopes[-1]}.{plain(found)}".lstrip(".") if found and scopes[-1] is not None else None
            is_namespace = bool(name and match.group("namespace"))
            if is_namespace:
                self.namespaces.update(_and_outer(name))
            elif name:
                self.types.setdefault(name, set()).add(parameters)

    def under(self, namespace: str) -> 'Declared':
        """What is declared in a namespace, by the names that it has there."""
        inner, start = Declared(), len(namespace) + 1
        inner.namespaces = {name[start:] for name in self.namespaces if name.startswith(f"{namespace}.")}
        inner.types = {name[start:]: parameters for name, parameters in self.types.items() if name.startswith(f"{namespace}.")}
        return inner

    def has_type(self, name: str, arguments: int = 0) -> bool:
        """Whether a full name with a number of type arguments is the one of a type, or of something in a type."""
        return any((arguments if outer == name else 0) in self.types.get(outer, ()) for outer in _and_outer(name))

    def has_short_name(self, name: str, arguments: int = 0) -> bool:
        """Whether a name can be the one of a type, or of something in one, where its namespace is known."""
        first, *rest = name.split(".")
        return any(first == full.rpartition(".")[2] and (0 if rest else arguments) in parameters for full, parameters in self.types.items())


def _delegate(code: str) -> 'tuple[str, int]':
    """The name in a declaration of a delegate and its number of type parameters: they stand before the last brackets, without
    the constraints behind those."""
    head = CONSTRAINT_RE.split(code)[0].rstrip()
    depth = 0
    for index in range(len(head) - 1, -1, -1) if head.endswith(")") else ():
        depth += {")": 1, "(": -1}.get(head[index], 0)
        if depth == 0:
            match = DELEGATE_NAME_RE.search(head[:index])
            return (match.group(1), arity(head[match.end(1):])) if match else ("", 0)
    return "", 0


class Leading(NamedTuple):
    """A directive at the top of a file: `line` is the index of its first line. A using directive has its text without global,
    and a target, where its name or type stands in the text; a preprocessor directive has none."""
    line: int
    text: str
    target: 'tuple[int, int] | None' = None
    alias: 'str | None' = None
    is_global: bool = False
    is_static: bool = False

    def same_alias(self, scopes: 'list[tuple[Declared, str]]') -> 'tuple[str, str]':
        """What a using alias has in common with the same one in another sample: its name, and its target with full names. At the
        top of a file, a name without global:: means the same as one with it."""
        target = self.text[slice(*self.target or (0, 0))]
        return plain(self.alias or ""), re.sub(r"\bglobal::", "", plain(full_names(target, target, scopes, namespaces=True)))

    def with_prefix(self, text: str, prefix: str) -> str:
        """A text of this using alias, such as the one with full names, with a prefix for the name of the alias."""
        return re.sub(r"(\busing\s+(?:unsafe\s+)?@?)", rf"\1{prefix}", text)

    def holds_for_all(self, declared: Declared) -> bool:
        """Whether it is a global using directive for every sample. One that names what its own sample declares is not: another
        sample with the same text has a type of its own for it."""
        target = self.text[slice(*self.target or (0, 0))]
        return self.is_global and full_names(target, target, [(declared, "")], namespaces=True) == target

    def with_full_names(self, scopes: 'list[tuple[Declared, str]]') -> 'tuple[str, str]':
        """The directive with the full name of what a scope declares, the first of which is the sample, and the namespace it
        names when a scope declares that: then it has a directive for both, as a package can have the namespace too."""
        if self.target is None:
            return self.text, ""
        start, end = self.target
        head, target, tail = self.text[:start], self.text[start:end], self.text[end:]
        if self.holds_for_all(scopes[0][0]):
            head = f"global {head}"
        if self.alias or self.is_static:
            return head + full_names(target, target, scopes, namespaces=not self.is_static) + tail, ""
        name = re.sub(r"^global\s*::\s*", "", target)
        own = [scope for declared, scope in scopes if plain(name) in declared.namespaces]
        return " ".join([head + target + tail, *(f"{head}global::{scope}.{name}{tail}" for scope in own)]), name if own else ""


def leading(text: str, code: str) -> 'tuple[list[Leading], int]':
    """The directives at the top of the text, and where they end. A # with something in front of it on its line, also a comment,
    starts no directive, and the compiler has to see that line as it is."""
    found, end = [], 0
    while match := LEADING_RE.match(code, end):
        start = match.start("directive") if match.group("directive") else match.start("using")
        line = code.count("\n", 0, start)
        start_of_line = text.rfind("\n", 0, start) + 1
        if match.group("directive") and text[start_of_line:start].strip():
            return [item for item in found if item.line < line], min(end, start_of_line)
        end = match.end()
        if match.group("directive"):
            found.append(Leading(line, text[start:end].rstrip()))
        else:
            target = match.start("target") - start, match.end("target") - start
            found.append(Leading(line, code[start:end], target, match.group("alias"), bool(match.group("global")), bool(match.group("static"))))
    return found, end


def _is_label(before: str, after: str) -> bool:
    """Whether a name between two pieces of code only labels something: an argument or a property, as in (A: 1, B = 2), or a
    part of a tuple, as in (int A, int B)."""
    word = re.search(r"@?\w+$", before)
    return after.startswith(("=", ":")) or before.endswith((">", "]", "?", ")", "*")) or bool(word) and word.group() not in BEFORE_TYPE


def _is_attribute(before: str) -> bool:
    """Whether the name after a piece of code is the one of an attribute, and not one in its arguments."""
    return before.endswith((":", ",")) and [before.count(open_) - before.count(close) for open_, close in ("[]", "()", "<>")] == [1, 0, 0]


def _names(code: str) -> 'Iterator[tuple[re.Match, list[str], int]]':
    """The names in a type or in attributes that can be the one of a type: where each one stands, the names that it can have, and
    its number of type arguments. An attribute goes by its name without Attribute too. A class with just that name does not
    count then, as in [Category(Category.Slow)]: it can be one that is no attribute."""
    for match in NAME_RE.finditer(code):
        if match.group("name").partition(".")[0].strip() in KEYWORDS:
            continue
        name = plain(match.group("name"))
        before, after = code[:match.start()].rstrip(), code[match.end():]
        if "." not in name and _is_label(before, after.lstrip()):
            continue
        names = [name]
        if _is_attribute(before):
            names = [f"{name}Attribute", *([name] if "." in name or name.endswith("Attribute") else [])]
        yield match, names, arity(after)


def full_names(text: str, code: str, scopes: 'list[tuple[Declared, str]]', namespaces: bool = False) -> str:
    """The text, a type or attributes, with a full name for each type that one of the scopes declares (the first one that
    does), and with `namespaces` for each namespace too. `scopes` has what each scope declares and the namespace it is in."""
    out, end = [], 0
    for match, names, arguments in _names(code):
        scope = next((scope for declared, scope in scopes if any(
            declared.has_type(name, arguments) or namespaces and name in declared.namespaces for name in names)), None)
        if scope is not None:
            out += [text[end:match.start()], f"global::{scope}."]
            end = match.start("name")
    return "".join([*out, text[end:]])


def declared_names(code: str, scopes: 'list[tuple[Declared, str]]') -> 'frozenset[str]':
    """The names in attributes that can be the one of a type in a scope, also where a using directive tells its namespace."""
    return frozenset(name for _, names, arguments in _names(code) for name in names
                     if any(declared.has_type(name, arguments) or declared.has_short_name(name, arguments) for declared, _ in scopes))


def alias_places(code: str, alias: str) -> 'set[int]':
    """Where the code of attributes names a using alias: the index of each of those names, behind its @. An attribute goes by its
    name without Attribute too, unless it has an @."""
    places = set()
    for match in NAME_RE.finditer(code):
        first, dot, _ = match.group("name").partition(".")
        first, before, after = first.rstrip(), code[:match.start()].rstrip(), code[match.end():].lstrip()
        # In A.B and A::B, the alias can be A.
        alone = not dot and not after.startswith("::")
        if match.group("root") or first in KEYWORDS or alone and _is_label(before, after):
            continue
        if alias == plain(first) or alone and alias == f"{first}Attribute" and _is_attribute(before):
            places.add(match.start("name") + first.startswith("@"))
    return places


def with_prefix(text: str, code: str, aliases: Iterable[str], prefix: str) -> str:
    """The text of attributes with a prefix for the names of these using aliases. nameof(A) gives the name of the alias, so it
    stays as it is."""
    for place in sorted(set().union(*(alias_places(code, alias) for alias in aliases)), reverse=True):
        if not (NAMEOF_RE.search(code[:place]) and re.match(r"\w+\s*\)", code[place:])):
            text = text[:place] + prefix + text[place:]
    return text
