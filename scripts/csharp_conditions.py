#!/usr/bin/env python3
"""Works out the #if and #region directives of C# text, for readme_samples.py.

It does so for a set of symbols, as the C# compiler does: a directive in a string or a comment is none, except where a
condition is false, as the compiler looks for nothing but directives there. A #define or #undef in the text counts too.
"""
import re
from collections.abc import Callable, Iterable

import csharp_text

BLOCK_RE = re.compile(r"\s*#\s*(if|elif|else|endif|region|endregion)\b(.*)")
# The other directives. The compiler reports one that it does not know where a condition is false too.
OTHER_RE = re.compile(r"\s*#\s*(?:(?:define|undef)\s+[^\W\d]|(?:error|warning|line|pragma|nullable|load|r)\b|:)")
DIRECTIVE_RE = re.compile(r"\s*#")
DEFINE_RE = re.compile(r"\s*#\s*(define|undef)\s+(\w+)")
TOKEN_RE = re.compile(r"\|\||&&|==|!=|\w+|\S")
# The operators of a condition, from the one that binds least.
OPERATORS: 'tuple[dict[str, Callable[[bool, bool], bool]], ...]' = (
    {"||": lambda left, right: left or right},
    {"&&": lambda left, right: left and right},
    {"==": lambda left, right: left == right, "!=": lambda left, right: left != right},
)


def resolve(text: str, symbols: Iterable[str]) -> 'tuple[list[str], dict[str, int]]':
    """The lines of the text, and the symbols from outside it that a condition uses, each with the index of the first line that
    does. The lines that do not compile are empty, and so are the directives of an #if and a #region. One that the compiler
    would not accept is an #error."""
    resolver = _Resolver(text, symbols)
    resolver.code(0, csharp_text.CODE)
    for block in resolver.open:
        resolver.lines[block.number] = f"#error This #{block.name} has no #end{block.name}"
    return resolver.lines, resolver.used


def value_of(condition: str, is_defined: Callable[[str], bool]) -> bool:
    """Whether a condition holds. Raises ValueError for one that is not valid C#."""
    tokens = [*TOKEN_RE.findall(condition), ""]
    value = _operation(tokens, 0, is_defined)
    if tokens != [""]:
        raise ValueError(condition)
    return value


def _operation(tokens: list[str], level: int, is_defined: Callable[[str], bool]) -> bool:
    """Takes the operators of a level, with their operands, from the front of the tokens. Every symbol counts as used, also
    when the ones before it decide."""
    if level == len(OPERATORS):
        return _operand(tokens, is_defined)
    value = _operation(tokens, level + 1, is_defined)
    while operator := OPERATORS[level].get(tokens[0]):
        tokens.pop(0)
        value = operator(value, _operation(tokens, level + 1, is_defined))
    return value


def _operand(tokens: list[str], is_defined: Callable[[str], bool]) -> bool:
    token = tokens.pop(0)
    if token == "!":
        return not _operand(tokens, is_defined)
    if token == "(":
        value = _operation(tokens, 0, is_defined)
        if tokens.pop(0) != ")":
            raise ValueError(token)
        return value
    if not token.isidentifier():
        raise ValueError(token)
    return token == "true" if token in ("true", "false") else is_defined(token)


class _Open:
    """An #if or a #region that is not closed: its line, whether the lines around it compile, whether one of its branches did, and
    whether it had its #else."""

    def __init__(self, name: str, number: int, outside: bool):
        self.name = name
        self.number = number
        self.outside = outside
        self.compiled = False
        self.had_else = False


class _Resolver(csharp_text.Scanner):
    """Goes through the text once. `compiles` tells whether the lines from here on do."""

    def __init__(self, text: str, symbols: Iterable[str]):
        super().__init__(text)
        self.lines = text.split("\n")
        self.symbols = set(symbols)
        self.own: set[str] = set()
        self.used: dict[str, int] = {}
        self.open: list[_Open] = []
        self.compiles = True

    def directive(self, index: int) -> int:
        end = super().directive(index)
        line = self.text[index:end]
        if match := DEFINE_RE.match(line):
            name = match.group(2)
            self.own.add(name)
            self.symbols = self.symbols | {name} if match.group(1) == "define" else self.symbols - {name}
        return self.block(index) if BLOCK_RE.match(line) else end

    def block(self, index: int) -> int:
        """From an #if, #region or one that belongs to it to the first line behind it that compiles, or to the end of the text."""
        for number in range(self.text.count("\n", 0, index), len(self.lines)):
            line = self.lines[number]
            match = BLOCK_RE.match(line)
            if match or OTHER_RE.match(line) or not DIRECTIVE_RE.match(line):
                self.lines[number] = ""
            if match:
                self.step(number, match.group(1), match.group(2).partition("//")[0].strip())
            index = min(self.end_of_line(index) + 1, len(self.text))
            if self.compiles:
                break
        return index

    def step(self, number: int, name: str, text: str) -> None:
        if name in ("if", "region"):
            self.open.append(_Open(name, number, self.compiles))
        elif not self.open or (name == "endregion") != (self.open[-1].name == "region") or name != "endif" and self.open[-1].had_else:
            self.lines[number] = f"#error There is no open #{'region' if name == 'endregion' else 'if'} for this #{name}"
            return
        if name in ("else", "endif") and text:
            self.lines[number] = f"#error Only a comment can stand behind #{name}"
        if name in ("endif", "endregion"):
            self.compiles = self.open.pop().outside
        elif name != "region":
            block = self.open[-1]
            self.compiles = (name == "else" or self.holds(number, name, text)) and block.outside and not block.compiled
            block.compiled = block.compiled or self.compiles
            block.had_else = name == "else"

    def holds(self, number: int, name: str, condition: str) -> bool:
        def is_defined(symbol: str) -> bool:
            if symbol not in self.own:
                self.used.setdefault(symbol, number)
            return symbol in self.symbols

        try:
            return value_of(condition, is_defined)
        except ValueError:
            self.lines[number] = f"#error The condition of this #{name} is not valid"
            return False
