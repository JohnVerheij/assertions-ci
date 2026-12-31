#!/usr/bin/env python3
"""Tests for csharp_conditions.py. Stdlib unittest only; run with: python -m unittest discover -s scripts -v"""
import unittest

import csharp_conditions


def _resolved(*lines, symbols=("A",)):
    return csharp_conditions.resolve("\n".join(lines), symbols)[0]


class ValueTests(unittest.TestCase):
    def test_a_condition_has_the_operators_of_csharp(self):
        for condition, expected in (("A", True), ("B", False), ("true", True), ("false", False), ("!B", True), ("! ! A", True), ("(B)", False),
                                    ("A||B&&B", True), ("(A || B) && B", False), ("B == false && A", True), ("A != B == A", True), ("!B == A", True),
                                    ("A == B || A", True), ("A && (B || !(A == B))", True)):
            with self.subTest(condition=condition):
                self.assertIs(csharp_conditions.value_of(condition, {"A"}.__contains__), expected)

    def test_a_condition_that_is_not_valid_is_an_error(self):
        for condition in ("", "A B", "(A", "A)", "!", "A &&", "|| A", "1", "A & B", "A = B", "@A", '"A"', "()", "A /* c */"):
            with self.subTest(condition=condition), self.assertRaises(ValueError):
                csharp_conditions.value_of(condition, {"A"}.__contains__)


class ResolveTests(unittest.TestCase):
    def test_only_the_lines_that_compile_stay(self):
        for lines, expected in (
            (("a", "#if A", "b", "#else", "c", "#endif", "d"), ["a", "", "b", "", "", "", "d"]),
            (("#if B", "a", "# elif A // c", "b", "#elif A", "c", "#else", "d", "  #endif"), ["", "", "", "b", "", "", "", "", ""]),
            (("#if B", "#if A", "a", "#else", "b", "#endif", "c", "#endif", "d"), ["", "", "", "", "", "", "", "", "d"]),
            (("#if A", "#if B", "a", "#endif", "b", "#endif"), ["", "", "", "", "b", ""]),
            (("#if(A)", "a", "#region it's (", "b", "#endregion c", "#endif"), ["", "a", "", "b", "", ""]),
            (("#if B", "#region", "#pragma x", "#endregion", "#endif", "a"), ["", "", "", "", "", "a"]),
            (("#pragma warning disable X", "#nullable enable"), ["#pragma warning disable X", "#nullable enable"]),
        ):
            with self.subTest(lines=lines):
                self.assertEqual(_resolved(*lines), expected)

    def test_a_define_in_the_text_counts_from_there(self):
        self.assertEqual(_resolved("#define B // c", "#undef A", "#if A || !B", "#define C", "#endif", "#if C", "a", "#endif", "#if B", "b", "#endif"),
                         ["#define B // c", "#undef A", "", "", "", "", "", "", "", "b", ""])

    def test_a_directive_in_a_string_or_a_comment_is_none(self):
        for lines in (('@"', "#if B", '"'), ('"""', "  #else", '  """'), ("/*", "#endif", "*/"), ("// #if B",), ('$"{', "1 /*", "#if B", '*/}"')):
            with self.subTest(lines=lines):
                self.assertEqual(_resolved(*lines), list(lines))
        self.assertEqual(_resolved("#if B", '@"', "#endif", '"'), ["", "", "", '"'])

    def test_what_the_compiler_does_not_accept_is_an_error(self):
        for lines, expected in (
            (("#if", "a", "#endif"), ["#error The condition of this #if is not valid", "", ""]),
            (("#if A", "#elif B B", "#endif"), ["", "#error The condition of this #elif is not valid", ""]),
            (("#if A", "a"), ["#error This #if has no #endif", "a"]),
            (("#if B", "a"), ["#error This #if has no #endif", ""]),
            (("#region a", "a"), ["#error This #region has no #endregion", "a"]),
            (("a", "#endif", "#else", "#elif A", "b"), ["a", *(f"#error There is no open #if for this #{name}" for name in ("endif", "else", "elif")), "b"]),
            (("#if B", "#else", "#else", "a", "#endif"), ["", "", "#error There is no open #if for this #else", "a", ""]),
            (("#if A", "#endregion", "#endif"), ["", "#error There is no open #region for this #endregion", ""]),
            (("#if A", "#region", "#endif", "#endregion", "#endif"), ["", "", "#error There is no open #if for this #endif", "", ""]),
            (("#if A", "#else B", "#endif B"), ["", "#error Only a comment can stand behind #else", "#error Only a comment can stand behind #endif"]),
            (("#if B", "#endiv", "#define", "a", "#endif"), ["", "#endiv", "#define", "", ""]),
        ):
            with self.subTest(lines=lines):
                self.assertEqual(_resolved(*lines), expected)

    def test_the_symbols_from_outside_have_their_first_line(self):
        lines = ("#if A", "#elif B || A && true", "#endif", "#define C", "#if C || D", "#endif", "#if B", "#endif")
        self.assertEqual(csharp_conditions.resolve("\n".join(lines), ["A"])[1], {"A": 0, "B": 1, "D": 4})


if __name__ == "__main__":
    unittest.main()
