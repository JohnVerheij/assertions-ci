#!/usr/bin/env python3
"""Tells code, literals and comments apart in C# text, for readme_samples.py.

It follows the C# specification for every kind of string and comment, also for the code between the braces of an
interpolated string, which can have strings and comments of its own. Text under a false `#if` is read as code too:
csharp_conditions.py takes that out first.
"""
import re

# The kind of a character. A directive, such as #if, is code. HOLE is the code in an interpolated string.
CODE, LITERAL, LINE_COMMENT, BLOCK_COMMENT, HOLE = "c", "l", "/", "*", "h"
DIRECTIVE_RE = re.compile(r"[^\S\n]*#")
STRING_RE = re.compile(r'(\$*@?\$?)("+)')
CHARACTER_RE = re.compile(r"'(?:\\.|[^'\\\n])*'?")


def kinds(text: str, holes: bool = False) -> str:
    """The kind of every character of the text, in a string of the same length. Without `holes`, the code in an interpolated
    string is a part of the literal."""
    scanner = Scanner(text)
    scanner.code(0, CODE)
    found = "".join(scanner.kinds)
    return found if holes else found.replace(HOLE, LITERAL)


def masked(text: str, directives: bool = True, holes: bool = False) -> str:
    """The text with a quote for each character of a literal and a space for each one of a comment, and without `directives`
    for each one of a directive. So every character keeps its place, and a pattern finds code only. With `holes`, that
    includes the code in an interpolated string."""
    marks = {LITERAL: '"', LINE_COMMENT: " ", BLOCK_COMMENT: " "}
    code = "".join(character if character == "\n" else marks.get(kind, character) for character, kind in zip(text, kinds(text, holes)))
    return code if directives else re.sub(r"(?m)^[^\S\n]*#.*$", lambda match: " " * len(match.group()), code)


class Scanner:
    """Goes through the text once. Every method takes an index, marks the characters from there, and returns the next index."""

    def __init__(self, text: str):
        self.text = text
        self.kinds = [CODE] * len(text)

    def mark(self, start: int, end: int, kind: str) -> int:
        end = min(end, len(self.text))
        self.kinds[start:end] = kind * (end - start)
        return end

    def end_of_line(self, index: int) -> int:
        end = self.text.find("\n", index)
        return len(self.text) if end < 0 else end

    def run(self, index: int) -> int:
        """How many times the character at an index is there in a row."""
        rest = self.text[index:]
        return len(rest) - len(rest.lstrip(rest[0]))

    def code(self, index: int, kind: str) -> int:
        """Code: to the end of the text, or in an interpolated string to the brace that ends it, or to the colon before a
        format, which C# sees in the `::` of a name too."""
        depth = 0
        while index < len(self.text):
            character = self.text[index]
            at_line_start = index == 0 or self.text[index - 1] == "\n"
            if kind == CODE and at_line_start and DIRECTIVE_RE.match(self.text, index):
                index = self.directive(index)
            elif self.text.startswith("//", index):
                index = self.mark(index, self.end_of_line(index), LINE_COMMENT)
            elif self.text.startswith("/*", index):
                index = self.block_comment(index)
            elif match := STRING_RE.match(self.text, index):
                index = self.string(index, *match.groups())
            elif character == "'":
                index = self.mark(index, CHARACTER_RE.match(self.text, index).end(), LITERAL)
            elif kind == HOLE and depth == 0 and character in "}:":
                return index
            else:
                depth += (character in "([{") - (character in ")]}")
                index = self.mark(index, index + 1, kind)
        return index

    def directive(self, index: int) -> int:
        """A line with a directive has no strings and no /* comments: the text of a #region can have a quote of its own."""
        end = self.end_of_line(index)
        comment = self.text.find("//", index, end)
        return end if comment < 0 else self.mark(comment, end, LINE_COMMENT)

    def block_comment(self, index: int) -> int:
        end = self.text.find("*/", index + 2)
        if end < 0:
            # The compiler has to report a comment that never ends, so its start is code: that is never left out.
            return self.mark(self.mark(index, index + 2, CODE), len(self.text), LITERAL)
        return self.mark(index, end + 2, BLOCK_COMMENT)

    def string(self, index: int, prefix: str, quotes: str) -> int:
        """A string: regular, verbatim (@) or raw (three quotes or more), each of them interpolated with a $."""
        verbatim, dollars = "@" in prefix, prefix.count("$")
        size = 1 if verbatim else len(quotes)
        index = self.mark(index, index + len(prefix) + size, LITERAL)
        if size == 2:
            return index
        raw = size > 2
        # A raw string has more lines when nothing stands behind its first quotes, and a verbatim one always can. In an
        # interpolated raw one the format behind a colon can have a line break too.
        one_line = not dollars and bool(self.text[index:self.end_of_line(index)].strip()) if raw else not verbatim
        while index < len(self.text):
            character, count = self.text[index], 1
            if character == '"':
                count = self.run(index)
                if raw and count >= size or not raw and not (verbatim and count > 1):
                    return self.mark(index, index + (count if raw else 1), LITERAL)
                count = count if raw else 2
            elif character == "{" and dollars:
                count = self.run(index)
                if count >= dollars if raw else count % 2:
                    index = self.code(self.mark(index, index + count, LITERAL), HOLE)
                    continue
            elif character == "\n" and one_line:
                return index
            elif character == "\\" and not raw and not verbatim:
                count = 2
            index = self.mark(index, index + count, LITERAL)
        return index
