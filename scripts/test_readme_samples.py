"""Unit tests for readme_samples.py. Run with: python -m unittest discover -s scripts -v"""

import contextlib
import io
import os
import runpy
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import readme_samples as rs

Q = '"' * 3  # the delimiter of a raw string literal


def _sample(*lines, first_line=10, symbols=()):
    return rs.Sample("README.md", first_line, list(lines), symbols=symbols)


def _kinds(*lines):
    leading, parts = rs.parts_of(_sample(*lines))
    return ["global " * directive.is_global + directive.text for directive in leading], [(part.kind, part.start, part.lines) for part in parts]


def _render(*samples, prelude=()):
    """The generated file of each sample, which is a list of lines, in one assembly."""
    samples = [_sample(*lines) for lines in samples]
    assembly = rs.Assembly(samples, [_sample(*prelude)])
    return [rs.render(sample, number, assembly) for number, sample in enumerate(samples, 1)]


def _usings(text):
    return [line for line in text.split("\n") if line.startswith(("using ", "global "))]


class SamplesOfTests(unittest.TestCase):
    def test_csharp_blocks_are_samples_and_others_are_not(self):
        text = "# T\n```csharp\nvar a = 1;\n```\n```cs\nvar b = 2;\n```\n```C#\nvar c = 3;\n```\n```json\n{}\n```\n"
        samples, skipped = rs.samples_of("README.md", text)
        self.assertEqual([sample.lines for sample in samples], [["var a = 1;"], ["var b = 2;"], ["var c = 3;"]])
        self.assertEqual([sample.first_line for sample in samples], [3, 6, 9])
        self.assertEqual(skipped, 0)

    def test_no_compile_blocks_are_counted_not_compiled(self):
        samples, skipped = rs.samples_of("README.md", "```csharp no-compile\nnot code\n```\n")
        self.assertEqual((samples, skipped), ([], 1))

    def test_tilde_and_indented_fences(self):
        text = "- item\n  ~~~csharp\n  var a = 1;\n  ~~~\n```\nplain\n```\n"
        samples, _ = rs.samples_of("README.md", text)
        self.assertEqual(samples[0].lines, ["  var a = 1;"])

    def test_byte_order_mark_does_not_hide_the_first_block(self):
        samples, _ = rs.samples_of("README.md", "\ufeff```csharp\nvar a = 1;\n```\n")
        self.assertEqual(samples[0].lines, ["var a = 1;"])

    def test_unclosed_fence_is_reported_with_its_line(self):
        with self.assertRaises(rs.UnclosedFence) as raised:
            rs.samples_of("README.md", "# T\n\n```csharp\nvar a = 1;\n")
        self.assertTrue(str(raised.exception).startswith("README.md:3: this code block is never closed"))

    def test_text_after_a_fence_does_not_close_the_block(self):
        # The Metrics README case: the prose on the fence line kept the block open to the end of the file.
        with self.assertRaises(rs.UnclosedFence) as raised:
            rs.samples_of("README.md", "```csharp\nvar a = 1;\n``` More prose.\n\n## Next\n")
        self.assertTrue(str(raised.exception).startswith("README.md:1:"))

    def test_a_longer_fence_closes_and_a_shorter_or_other_one_does_not(self):
        text = "````csharp\nvar a = 1;\n```\n~~~~\n`````  \nafter\n"
        samples, _ = rs.samples_of("README.md", text)
        self.assertEqual(samples[0].lines, ["var a = 1;", "```", "~~~~"])

    def test_a_closing_fence_is_measured_from_the_list_item_content(self):
        text = "- item\n\n  ```csharp\n  var a = 1;\n    ```\n\n```csharp\nvar b = 2;\n```\n"
        samples, _ = rs.samples_of("README.md", text)
        self.assertEqual([sample.lines for sample in samples], [["  var a = 1;"], ["var b = 2;"]])

    def test_outside_a_list_a_closing_fence_has_at_most_three_spaces(self):
        with self.assertRaises(rs.UnclosedFence) as raised:
            rs.samples_of("README.md", "  ```csharp\nvar a = 1;\n    ```\n\n## Next\n")
        self.assertTrue(str(raised.exception).startswith("README.md:1:"))

    def test_a_block_inside_a_block_quote_is_no_sample(self):
        text = "> ```csharp\n> var a = 1; // CS0000, a mistake\n> ```\n\n```csharp\nvar b = 2;\n```\n"
        samples, skipped = rs.samples_of("README.md", text)
        self.assertEqual(([sample.lines for sample in samples], skipped), ([["var b = 2;"]], 0))

    def test_a_block_quote_ends_at_a_line_without_its_marker(self):
        # The quoted block ends with the quote, unclosed; the fence on the third line opens another unclosed block.
        with self.assertRaises(rs.UnclosedFence) as raised:
            rs.samples_of("README.md", "> ```csharp\nvar a = 1;\n```\n")
        self.assertTrue(str(raised.exception).startswith("README.md:1: this code block is never closed, so the rest "
                                                         "of the list item or block quote renders as code."))

    def test_a_block_that_ends_with_its_container_unclosed_fails_too(self):
        # A quoted fence, a blank line, prose and a later closed fence: the quote leaves its block unclosed.
        with self.assertRaises(rs.UnclosedFence) as raised:
            rs.samples_of("README.md", "> ```csharp\n> var a = 1;\n\nProse.\n\n```csharp\nvar b = 2;\n```\n")
        self.assertTrue(str(raised.exception).startswith("README.md:1:"))

    def test_an_unclosed_block_at_the_end_names_the_rest_of_the_readme(self):
        with self.assertRaises(rs.UnclosedFence) as raised:
            rs.samples_of("README.md", "```csharp\nvar a = 1;\n")
        self.assertIn("so the rest of the README renders as code", str(raised.exception))

    def test_a_fence_indented_four_spaces_is_indented_code_not_a_sample(self):
        samples, skipped = rs.samples_of("README.md", "Text.\n\n    ```csharp\n    var a = 1;\n    ```\n")
        self.assertEqual((samples, skipped), ([], 0))

    def test_triple_backtick_inline_code_at_a_line_start_opens_no_block(self):
        text = "```csharp``` is inline code.\n```csharp\nvar a = 1;\n```\n~~~csharp `x`\nvar b = 2;\n~~~\n"
        samples, _ = rs.samples_of("README.md", text)
        self.assertEqual([sample.lines for sample in samples], [["var a = 1;"], ["var b = 2;"]])

    def test_source_names_the_line_directive_path(self):
        samples, _ = rs.samples_of("README.md", "```csharp\nvar a = 1;\n```\n", "/repo/README.md")
        self.assertEqual((samples[0].readme, samples[0].source), ("README.md", "/repo/README.md"))


class PartsTests(unittest.TestCase):
    def test_leading_usings_are_hoisted(self):
        usings, parts = _kinds("// header", "using System.Numerics;", "global using static System.Math;",
                               "using V = System.Numerics.Vector3;", "", "var v = new V();", "using var x = Make();")
        self.assertEqual(usings, ["using System.Numerics;", "global using static System.Math;",
                                  "using V = System.Numerics.Vector3;"])
        self.assertEqual(parts, [("statements", 5, ["var v = new V();", "using var x = Make();"])])

    def test_statements_with_continuations_and_blank_lines_stay_one_part(self):
        _, parts = _kinds("await Assert.That(x)", "    .IsEqualTo(1);", "", "// next", "await Run();")
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0][2][-1], "await Run();")

    def test_static_local_function_is_a_statement(self):
        _, parts = _kinds("static int Twice(int x) => x * 2;", "await Assert.That(Twice(2)).IsEqualTo(4);")
        self.assertEqual([kind for kind, _, _ in parts], ["statements"])

    def test_member_with_attribute_and_body(self):
        _, parts = _kinds("[Test]", "public async Task Works()", "{", "    await Task.Yield();", "}")
        self.assertEqual(parts, [("member", 0, ["[Test]", "public async Task Works()", "{", "    await Task.Yield();",
                                                "}"])])

    def test_attribute_before_a_type_makes_a_type(self):
        _, parts = _kinds("[NotInParallel]", "public class MyTests", "{", "}")
        self.assertEqual(parts[0][0], "type")

    def test_an_attribute_on_the_line_of_its_declaration(self):
        for lines, parts in (
            (["[A] public class C { }", "var c = new C();"], [("type", 0), ("statements", 1)]),
            (["[A] [B(\"]\", D[1])] /* [ */ record R(int X);", "[A] enum E { }", "int a = 1;"], [("type", 0), ("type", 1), ("statements", 2)]),
            (["[A(", "  B[1],", "  \"]\")] public class C", "{", "}", "int a = 1;"], [("type", 0), ("statements", 5)]),
            (["[A]", "", "public", "// c", "sealed class C { }", "int a = 1;"], [("type", 0), ("statements", 5)]),
            (["[assembly: A(C.V)] [B] public class C { }", "int a = 1;"], [("assembly", 0), ("type", 0), ("statements", 1)]),
            (["[assembly: A(C.V)] [B]", "public class C { }", "int a = 1;"], [("assembly", 0), ("type", 0), ("statements", 2)]),
            (["[A] public void M() { }", "[A] static void N() { }", "M();"], [("member", 0), ("member", 1), ("statements", 2)]),
            (["[A] public void M()", "{", "    class_ = [1];", "}", "M();"], [("member", 0), ("statements", 4)]),
            (["[A] public int[] P { get; } =", "  [1, 2];", "int a = 1;"], [("member", 0), ("statements", 2)]),
        ):
            with self.subTest(lines=lines):
                self.assertEqual([(kind, start) for kind, start, _ in _kinds(*lines)[1]], parts)

    def test_every_kind_of_type(self):
        for line in ("union Pet(Cat, Dog);", "public closed class A { }", "record R(int X);", "public partial record struct S;", "record @event;", "delegate void D();",
                     "unsafe delegate int* D();"):
            with self.subTest(line=line):
                self.assertEqual([kind for kind, _, _ in _kinds(line)[1]], ["type"])
        for line in ("record = union;", "record.Run();", "union.Run();", "union += 1;", "delegate*<int, void> p = null;"):
            with self.subTest(line=line):
                self.assertEqual([kind for kind, _, _ in _kinds(line)[1]], ["statements"])
        self.assertEqual([kind for kind, _, _ in _kinds("public delegate * <int> P;")[1]], ["member"])

    def test_a_line_with_only_a_string_is_code(self):
        for lines in (('"a"', ".Run();"), (Q, "  a", "  " + Q + ".Run();"), ("Run();", '"b"', ".Run();")):
            with self.subTest(lines=lines):
                self.assertEqual(_kinds(*lines)[1], [("statements", 0, list(lines))])

    def test_two_usings_on_a_line(self):
        self.assertEqual(_kinds("using X; using static Y.Z; // c", "Run();"), (["using X;", "using static Y.Z;"], [("statements", 1, ["Run();"])]))

    def test_a_using_over_two_lines_and_code_on_the_line_of_a_using(self):
        self.assertEqual(_kinds("using Map =", "    List<int>; var a = 1;", "Run();"),
                         (["using Map =\n    List<int>;"], [("statements", 1, [" " * 14 + " var a = 1;", "Run();"])]))

    def test_a_line_that_goes_on_with_the_member_before_it(self):
        for line in ("    = [1, 2];", "    .Build();", "    ?? new X();", "    ;", "with { Y = 1 };", "switch", ", Q = 1;", ": null;", "| A.B;", "& A.B;", "^ A.B;", "% 2;", "< 2;", "> 2;"):
            with self.subTest(line=line):
                lines = ["public X P { get; }", line]
                self.assertEqual(_kinds(*lines, "Run();")[1], [("member", 0, [*lines, *(["Run();"] if line == "switch" else [])]), *([("statements", 2, ["Run();"])] if line != "switch" else [])])
        self.assertEqual(_kinds("public X P { get; }", "with // c", "{ Y = 1 };", "Run();")[1], [("member", 0, ["public X P { get; }", "with // c", "{ Y = 1 };"]), ("statements", 3, ["Run();"])])
        self.assertEqual([kind for kind, _, _ in _kinds("public X P { get; }", "switch (a) { }", "class T { }")[1]], ["member", "statements", "type"])
        # A variable can have the name with.
        for line in ("with = 1;", "with++;", "with.Run();", "with(1);", "with [0] = 1;"):
            with self.subTest(line=line):
                self.assertEqual([kind for kind, _, _ in _kinds("public X P { get; }", line)[1]], ["member", "statements"])

    def test_static_readonly_field_then_statements(self):
        _, parts = _kinds("static readonly Filter F = Filter.All(", "    A,", "    B);", "",
                          "await Assert.That(c).Has(F);")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("member", 0), ("statements", 4)])

    def test_expression_bodied_member_across_lines(self):
        _, parts = _kinds("public static bool Near(this P p, P q)", "    => p.X == q.X;", "await Run();")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("member", 0), ("statements", 2)])

    def test_type_then_statements(self):
        _, parts = _kinds("file static class Helpers", "{", "    public static int One() => 1;", "}",
                          "// Now in tests:", "await Assert.That(Helpers.One()).IsEqualTo(1);")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("type", 0), ("statements", 5)])

    def test_assembly_attribute(self):
        _, parts = _kinds("[assembly: Some.Attribute]", "[assembly: Other(", "    1)]", "", "[Test]",
                          "public async Task T() { }")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("assembly", 0), ("assembly", 1), ("member", 4)])

    def test_assembly_attribute_before_a_file_scoped_namespace(self):
        self.assertEqual(_kinds("using X;", "", "[assembly: A]", "", "namespace My.Tests;", "public class T { }"),
                         (["using X;"], [("assembly", 2, ["[assembly: A]"]), ("file", 4, ["namespace My.Tests;", "public class T { }"])]))

    def test_file_scoped_namespace(self):
        self.assertEqual(_kinds("using X;", "namespace My.Tests;", "public class A { }"),
                         (["using X;"], [("file", 1, ["namespace My.Tests;", "public class A { }"])]))

    def test_braces_in_strings_comments_and_characters_do_not_count(self):
        _, parts = _kinds('var a = "{";', "var b = '{';", 'var c = @"x\\" + "}"; // {', "/* { */ var d = 1;",
                          'var e = $"{a}";', "var f = @\"\"\"{\"\"\";", "public int X => 1;")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0), ("member", 6)])

    def test_escaped_quote_does_not_end_a_string(self):
        _, parts = _kinds('var a = "say \\"{\\" twice";', "public int X => 1;")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0), ("member", 1)])

    def test_a_string_in_an_interpolated_string_has_its_own_quotes(self):
        for text in ('$"{F("(", "/*", \'"\', $"{1}")}"', '$"{{ \\" {a}"', '$"{a["k"]} }} {new { B = "}" }}"', '$"{a}', '$@"{F("/*")}"', '$"{1 /* " */}"'):
            with self.subTest(text=text):
                _, parts = _kinds(f"var a = {text};", ";", "public int X => 1;")
                self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0), ("member", 2)])

    def test_the_text_of_a_directive_is_no_code(self):
        _, parts = _kinds("#pragma warning disable X // it's (", "var a = 1;", "#error it's ( /* a", "public int X => 1;")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 1), ("member", 3)])

    def test_a_block_comment_and_a_region_are_blank(self):
        sample = _sample("/* a", "#if X", "using Y;", "b */ using Z; /* c", "*/ /* d */ int e = 1; // f /* g", "  # region it's (", "#endregion")
        self.assertEqual(sample.lines, ["    ", "     ", "        ", "     using Z;     ", "           int e = 1; // f /* g", "", ""])
        self.assertEqual([(directive.line, directive.text) for directive in rs.parts_of(sample)[0]], [(3, "using Z;")])

    def test_a_directive_behind_a_comment_stays_for_the_compiler(self):
        self.assertEqual(_sample("/* a */ #define X", "/* b", "*/ #nullable enable // c").lines, ["/* a */ #define X", "    ", "*/ #nullable enable // c"])

    def test_a_block_comment_that_never_ends_stays_for_the_compiler(self):
        text = rs.render(_sample("class T { }", "", "/* a", "b"), 1)
        self.assertIn('#line 12 "README.md"\n/* a\nb\n', text)

    def test_only_the_lines_that_compile_have_parts(self):
        lines = ("#if X", "class A {", "#else", "#endif", "public int P => 1;", "#if X", "}", "#endif", "Run();")
        _, parts = _kinds(*lines)
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("member", 4), ("statements", 8)])
        _, parts = rs.parts_of(_sample(*lines, symbols=["X"]))
        self.assertEqual([(part.kind, part.start) for part in parts], [("type", 1), ("statements", 8)])

    def test_a_block_comment_between_declarations_is_dropped(self):
        _, parts = _kinds("class A { }", "/* one", "two */ class B { }")
        self.assertEqual(parts, [("type", 0, ["class A { }"]), ("type", 2, ["       class B { }"])])

    def test_open_block_comment_spans_lines(self):
        _, parts = _kinds("/* one {", "two { */", "var a = 1;")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 2)])

    def test_unterminated_literal_ends_with_the_line_and_its_brace_does_not_count(self):
        _, parts = _kinds("var c = '{", ";", "public int X => 1;")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0), ("member", 2)])

    def test_multi_line_raw_string_keeps_its_lines(self):
        _, parts = _kinds("var json = " + Q, "    [Information] hello", "    {", "    " + Q + ";",
                          "await Run(json);")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0)])

    def test_single_line_raw_and_empty_strings(self):
        _, parts = _kinds("var a = " + Q + "x { y" + Q + ";", 'var b = "";', "public int X => 1;")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0), ("member", 2)])

    def test_multi_line_verbatim_string_keeps_its_lines(self):
        _, parts = _kinds('var s = @"first ""quoted""', "[second] {", '";', "await Run(s);")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0)])

    def test_collection_expression_and_arguments_across_lines(self):
        _, parts = _kinds("int[] a =", "[", "    1, 2", "];", "list.AddRange(", "    [1, 2, 3]);")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0)])

    def test_indexer_continues_a_call_chain(self):
        _, parts = _kinds("await Assert.That(x).And", "    [0].IsNotNull();", "[Test]", "public void T() { }")
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 0), ("member", 2)])

    def test_alias_usings_and_leading_preprocessor_lines_are_hoisted(self):
        usings, parts = _kinds("#nullable enable", "using Alias = global::System.String;",
                               "using static global::System.Math;", "using Point = (int X, int Y);",
                               "using Names = System.Collections.Generic.List<string>;", "Point p = (1, 2);")
        self.assertEqual(usings, ["#nullable enable", "using Alias = global::System.String;",
                                  "using static global::System.Math;", "using Point = (int X, int Y);",
                                  "using Names = System.Collections.Generic.List<string>;"])
        self.assertEqual([(kind, start) for kind, start, _ in parts], [("statements", 5)])

    def test_using_declaration_is_a_statement(self):
        usings, parts = _kinds("using var stream = Open();", "using (var x = Make()) { }")
        self.assertEqual((usings, [kind for kind, _, _ in parts]), ([], ["statements"]))

    def test_later_preprocessor_line_stays_with_its_part(self):
        _, parts = _kinds("public int A => 1;", "#nullable enable", "await Run();")
        self.assertEqual([(kind, start, lines) for kind, start, lines in parts],
                         [("member", 0, ["public int A => 1;", "#nullable enable"]), ("statements", 2, ["await Run();"])])

    def test_lambda_with_braces_keeps_its_lines(self):
        _, parts = _kinds("Run(() =>", "{", "    public_value = 1;", "});")
        self.assertEqual(len(parts), 1)

    def test_comment_between_declarations_is_dropped(self):
        _, parts = _kinds("public int A => 1;", "// between", "", "public int B => 2;")
        self.assertEqual([(kind, start, lines) for kind, start, lines in parts],
                         [("member", 0, ["public int A => 1;"]), ("member", 3, ["public int B => 2;"])])

    def test_leading_comments_and_blank_lines_are_skipped(self):
        _, parts = _kinds("", "// intro", "var a = 1;")
        self.assertEqual(parts, [("statements", 2, ["var a = 1;"])])


    def test_a_directive_belongs_to_the_part_before_it(self):
        _, parts = _kinds("[assembly: A]", "#line 5", "[assembly: B(", "#pragma warning disable X", "    2)]", "#nullable enable", "// c",
                          "class T { }", "#nullable disable")
        self.assertEqual(parts, [("assembly", 0, ["[assembly: A]", "#line 5"]),
                                 ("assembly", 2, ["[assembly: B(", "#pragma warning disable X", "    2)]", "#nullable enable"]),
                                 ("type", 7, ["class T { }", "#nullable disable"])])


class RenderTests(unittest.TestCase):
    def test_statements_compile_in_an_async_method(self):
        text = rs.render(_sample("using X;", "await Run();"), 3)
        self.assertEqual(text, "\n".join([
            "// Sample 3 of README.md, written by readme_samples.py.",
            '#line 10 "README.md"', "using X;", "#line default",
            "namespace ReadmeSamples.Sample003", "{",
            "public partial class __ReadmeSample : global::ReadmeSamples.Prelude", "{",
            "public async global::System.Threading.Tasks.Task __ReadmeSampleAsync()", "{",
            '#line 11 "README.md"', "await Run();", "#line default", "}", "}", "}"]) + "\n")

    def test_a_sample_is_no_generated_code_for_the_analyzers(self):
        # The analyzers of the test framework then find a missing await, which is what a reader would copy.
        self.assertNotIn("auto-generated", rs.render(_sample("await Run();"), 1))

    def test_a_directive_holds_for_what_stands_after_it_in_the_sample(self):
        restore = "#nullable restore\n#pragma warning restore\n"
        text = rs.render(_sample("#pragma warning disable A // [", "using X;", "Run();", "#nullable disable", "class T { }", "#region b", "# pragma  warning disable B",
                                 "Run();", "#pragma checksum"), 1)
        top = restore + "#pragma warning disable A // [\n"
        self.assertIn(top + "#nullable disable\n#line 14 ", text)
        self.assertIn("{\n" + top + '#line 12 "README.md"\nRun();\n#nullable disable\n#line default\n'
                      + top + '#nullable disable\n# pragma  warning disable B\n#line 17 "README.md"\nRun();', text)
        file = rs.render(_sample("[assembly: A]", "#nullable disable", "namespace My;", "class T { }"), 1)
        self.assertIn(restore + '#nullable disable\n#line 12 "README.md"\nnamespace ', file)
        # In the namespace itself, which is the last part and keeps its place, a directive is where it was.
        self.assertNotIn("restore", rs.render(_sample("[assembly: A]", "namespace My;", "#nullable disable", "class T { }"), 1))

    def test_a_using_directive_in_another_place_keeps_its_directives(self):
        top = ("#nullable enable // a", "global using A = List<T?>;", "#nullable disable", "using B = X.B;", "#pragma warning disable C", "class T { }")
        reset = "#nullable restore\n#pragma warning restore\n"
        moved = [f'{reset}#nullable enable // a\n#line 11 "README.md"\nusing A = List<global::ReadmeSamples.Sample00{{}}.T?>;\n#line default\n{reset}',
                 f'{reset}#nullable enable // a\n#nullable disable\n#line 13 "README.md"\nusing B = X.B;\n#line default\n{reset}']
        after = "#nullable enable // a\n#nullable disable\n#pragma warning disable C\n#line default\n"
        self.assertIn(f'#pragma warning disable C\n{moved[0].format(1)}{after}namespace ', rs.render(_sample(*top), 1))
        # The same for an alias that goes into the namespace.
        text = _render(("global using B = X.Other;",), top)[1]
        self.assertIn(f"{{\n{moved[1]}{after}", text)
        self.assertIn(moved[0].format(2), text[:text.index("\nnamespace ")])

    def test_directives_at_the_top_only_hold_for_the_whole_file(self):
        self.assertNotIn("restore", rs.render(_sample("#nullable disable", "using X;", "#pragma warning disable A", "Run();", "class T { }"), 1))

    def test_members_compile_in_the_class_without_a_method(self):
        text = rs.render(_sample("public int X => 1;"), 1)
        self.assertIn("public partial class __ReadmeSample ", text)
        self.assertNotIn("__ReadmeSampleAsync", text)

    def test_types_only_need_no_class(self):
        text = rs.render(_sample("[assembly: A]", "public class T { }"), 1)
        self.assertNotIn("class __ReadmeSample", text)
        self.assertLess(text.index("[assembly: A]"), text.index("namespace ReadmeSamples.Sample001"))
        self.assertLess(text.index("namespace ReadmeSamples.Sample001"), text.index("public class T { }"))

    def test_an_assembly_attribute_is_in_one_sample_only(self):
        first, second, third = _render(
            ("[assembly: A(1)]", "namespace My;", "class T { }"),
            ("[assembly:  A(1)]", "[assembly: B]", "namespace My;", "class T { }"),
            ("[assembly: A(1)]", "class T { }"))
        self.assertIn('#line 10 "README.md"\n[assembly: A(1)]\n#line default\n#line 11 "README.md"\nnamespace ', first)
        self.assertNotIn("A(1)", second + third)
        self.assertIn("[assembly: B]", second)
        self.assertIn("class T { }", third)

    def has_attribute(self, *samples, prelude=()):
        """Which of the files of samples that end with the attribute [assembly: A("x")] have it."""
        return ['[assembly: A("x")]' in text for text in _render(*((*lines, '[assembly: A("x")]') for lines in samples), prelude=prelude)]

    def test_an_assembly_attribute_with_a_name_of_another_alias_is_another_one(self):
        for name in ("A", "AAttribute"):
            with self.subTest(name=name):
                self.assertEqual(self.has_attribute((f"using {name} = X.One;",), (f"using {name} = X.Two;",), (f"using {name}=X.One;",), ()), [True, True, False, True])

    def test_a_global_alias_is_one_of_every_sample(self):
        self.assertEqual(self.has_attribute((), ("global using A = X.One;",), ("using A = X.One;",)), [True, False, False])
        self.assertEqual(self.has_attribute((), ("using A = X.One;",), prelude=("global using A = X.One;",)), [True, False])

    def test_an_alias_that_an_assembly_attribute_does_not_use_does_not_count(self):
        self.assertEqual(self.has_attribute(("using B = X.One;",), ("using B = X.Two;",), ("using X;",), ("using X; // or using A = Y;",)), [True, False, False, False])
        # The name of a property is no alias.
        texts = _render(("[assembly: B(A = 1)]",), ("using A = X.One;", "[assembly: B(A = 1)]"))
        self.assertEqual(["[assembly: B(A = 1)]" in text for text in texts], [True, False])

    def test_a_repeated_assembly_attribute_stays_in_a_sample_without_its_type(self):
        # The type is missing there, and the compiler has to say so. Samples that all declare it are one file shown twice.
        attribute = "[assembly: A(typeof(Db), Size = 1)]"
        for declaration in ("class Db { }", "record struct Db(int X);", "delegate List<int> Db(int x);", "union Db(A, B);", "namespace My { class Db { } }",
                            "class AAttribute { }"):
            with self.subTest(declaration=declaration):
                self.assertEqual(["[assembly" in text for text in _render(*[(attribute, line) for line in (declaration, declaration, "", "", declaration)])],
                                 [True, False, True, False, False])
        for declaration in ("class Size { }", "class Other { }", "class D { }", "class Db<T> { }", "class A { }"):
            with self.subTest(declaration=declaration):
                self.assertEqual(["[assembly" in text for text in _render((attribute, declaration), (attribute,))], [True, False])
        hole = '[assembly: A($"{nameof(Db)} Other")]'
        self.assertEqual(["[assembly" in text for text in _render((hole, "class Db { }"), (hole, "class Db { }", "class Other { }"), (hole,))], [True, False, True])
        self.assertEqual(["[assembly" in text for text in _render((attribute,), (attribute, "class Db { }"), prelude=("namespace ReadmeSamples;", "class Db { }"))], [True, False])

    def test_the_directives_after_an_assembly_attribute_that_is_left_out_stay(self):
        lines = ("using X;", "[assembly: A(", "    1)]", "#nullable disable", "[assembly: B] /*", "# c */", "class T { }")
        first, second = _render(lines, lines)
        restore = "#nullable restore\n#pragma warning restore\n"
        self.assertIn(restore + '#line 11 "README.md"\n[assembly: A(\n    1)]\n#nullable disable\n#line default\n'
                      + restore + '#nullable disable\n#line 14 "README.md"\n[assembly: B]   \n#line default\nnamespace ', first)
        self.assertIn("using X;\n#line default\nnamespace ", second)
        self.assertIn(restore + '#nullable disable\n#line 16 "README.md"\nclass T { }', second)

    def test_comments_spaces_and_directives_in_a_repeated_assembly_attribute_do_not_count(self):
        texts = _render(
            ('[assembly: A("a // b", 1)] // once',), ('[assembly:A("a // b",1)]',), ("[assembly: A( // the name", '    "a // b", /* the', "    number */ 1)]"),
            ("[assembly: A(", "#pragma warning disable X", '"a // b", 1)]'),
            ('[assembly: A("a // c", 1)]',), ('[assembly: A("a  // b", 1)]',), ('[assembly: A(@"a', 'b")]',), ('[assembly: A(@"a', '', 'b")]',))
        self.assertEqual(["[assembly" in text for text in texts], [True, False, False, False, True, True, True, True])

    def test_an_assembly_attribute_twice_in_one_sample_stays(self):
        first, second = _render(*[("[assembly: A]", "[assembly: A]")] * 2)
        self.assertEqual((first.count("[assembly: A]"), second.count("[assembly: A]")), (2, 0))

    def test_an_assembly_attribute_has_the_full_name_of_a_type_of_its_sample(self):
        for lines, name in (
            (("class T { }",), "T"),
            (("namespace My.Tests;", "class T { }"), "My.Tests.T"),
            (("namespace My.Tests", "{", "class T { }", "}"), "My.Tests.T"),
            (("namespace @event { class T { } }",), "@event.T"),
        ):
            with self.subTest(name=name):
                text, = _render((f"[assembly: A(typeof({name}))]", *lines))
                self.assertIn(f"\n[assembly: A(typeof(global::ReadmeSamples.Sample001.{name}))]\n", text)
        text, = _render(("[assembly: A(", "    typeof(Shared), typeof(Other))]"), prelude=("namespace ReadmeSamples { class Shared { } }", "class Other { }"))
        self.assertIn('#line 10 "README.md"\n[assembly: A(\n    typeof(global::ReadmeSamples.Shared), typeof(Other))]\n', text)

    def test_a_using_has_the_full_name_of_a_type_of_the_sample(self):
        for using, expected in (
            ("using static Helpers;", "using static global::ReadmeSamples.Sample001.Helpers;"),
            ("global  using H = Helpers; // the helpers", "using H = global::ReadmeSamples.Sample001.Helpers;"),
            ("global  using S = Shared;", "global using S = global::ReadmeSamples.Shared;"),
            ("using L = System.Collections.Generic.List<Helpers>;", "using L = System.Collections.Generic.List<global::ReadmeSamples.Sample001.Helpers>;"),
            ("using static My.@event.T;", "using static global::ReadmeSamples.Sample001.My.@event.T;"),
            ("using E = My.@event;", "using E = global::ReadmeSamples.Sample001.My.@event;"),
            ("using S = Shared;", "using S = global::ReadmeSamples.Shared;"),
            ("using static X.Helpers;", "using static X.Helpers;"),
        ):
            with self.subTest(using=using):
                text, = _render((using, "static class Helpers { }", "namespace My.@event { class T { } }"), prelude=("namespace ReadmeSamples;", "class Shared { }"))
                self.assertEqual(_usings(text), [expected])

    def test_a_using_of_a_namespace_of_the_sample_names_the_one_of_a_package_too(self):
        samples = [rs.Sample("README.md", 10, lines) for lines in (
            ["using My.@event; using X;", "namespace My.@event", "{", "class T { }", "}"], ["using My;", "", "namespace My.App;", "class T { }"], ["using My;"])]
        assembly = rs.Assembly(samples)
        self.assertEqual([_usings(rs.render(sample, number, assembly)) for number, sample in enumerate(samples, 1)], [
            ["using My.@event; using global::ReadmeSamples.Sample001.My.@event;", "using X;"],
            ["using My; using global::ReadmeSamples.Sample002.My;"], ["using My;"]])
        # The compiler accepts the first one of each pair when no package has the namespace.
        self.assertEqual(assembly.namespaces_file().split("\n")[1:], ["namespace My { }", "namespace My.@event { }", ""])

    def test_a_global_using_of_something_of_the_sample_is_for_that_sample(self):
        # Every sample with the line has its own type for it. C# wants the global ones first.
        lines = ("#define X", "global using static Helpers;", "global using H = Helpers;", "global using Y;", "using Z;", "static class Helpers { }")
        self.assertEqual([_usings(text) for text in _render(lines, lines)], [
            ["global using Y;", "using Z;", f"using static global::ReadmeSamples.Sample{number}.Helpers;", f"using H = global::ReadmeSamples.Sample{number}.Helpers;"]
            for number in ("001", "002")])

    def test_a_type_inside_the_class_of_the_members_has_no_full_name_in_a_using(self):
        text, = _render(("using H = Helpers;", "private int a; class Helpers { }"), prelude=("namespace ReadmeSamples { class Helpers { } }",))
        self.assertEqual(_usings(text), ["using H = global::ReadmeSamples.Helpers;"])

    def test_a_sample_with_only_directives(self):
        for lines in (("#nullable enable",), ("using A;", "#pragma warning disable X")):
            with self.subTest(lines=lines):
                text, = _render(lines)
                self.assertEqual([line for line in text.split("\n") if line in lines], list(lines))

    def test_usings_for_the_names_that_stay_in_an_assembly_attribute(self):
        attribute, types = '[assembly: Category($"{Category.Slow}")]', "using global::ReadmeSamples.Sample001;"
        shared = "using global::ReadmeSamples;"
        for lines, prelude, expected in (
            ((attribute, "class Category { }"), (), [types]), ((attribute,), ("namespace ReadmeSamples { class Category { } }",), [shared]),
            ((attribute, "class T { }"), ("namespace ReadmeSamples { class Category { } }",), [types, shared]), (("class Category { }",), (), []),
            ((attribute, "namespace My { class Category { } }"), ("class Category { }",), []),
        ):
            with self.subTest(lines=lines, prelude=prelude):
                text, = _render(lines, prelude=prelude)
                self.assertEqual(_usings(text), expected)
                self.assertEqual(attribute in text, attribute in lines)

    def test_an_alias_with_another_target_than_a_global_one_is_in_the_namespace(self):
        start = "namespace ReadmeSamples.Sample00{}\n{{\n#line 10 \"README.md\"\nusing A = {};\n#line default\n"
        texts = _render(("global using A = X.One;",), ("using A = T;", "class T { }"), ("global using A = T;", "class T { }"), ("using A = global::X.One;",),
                        ("using A = X.Two;", "namespace My; class V { }", "class W { }"), ("using A = X.Two;", "[assembly: A]"), ("using C = X.C;",),
                        ("using C = ReadmeSamples.P;",), prelude=("global using C = ReadmeSamples.P;", "namespace ReadmeSamples;", "class P { }"))
        self.assertIn(start.format(2, "global::ReadmeSamples.Sample002.T"), texts[1])
        self.assertIn(start.format(3, "global::ReadmeSamples.Sample003.T"), texts[2])
        self.assertIn('#line 11 "README.md"\nnamespace ReadmeSamples.Sample005.My;\n#line 10 "README.md"\nusing A = X.Two;\n#line default\n'
                      '#line 11 "README.md"\n              class V { }\nclass W { }\n', texts[4])
        self.assertIn(start.format(6, "X.Two"), texts[5])
        self.assertIn(start.format(7, "X.C").replace(" A ", " C "), texts[6])
        for text in (texts[3], texts[7]):
            self.assertEqual(_usings(text), [])

    def test_an_assembly_attribute_has_such_an_alias_by_another_name(self):
        for (using, attribute), (using_then, attribute_then) in (
            (("using A = X.Two;", "[assembly: A]"), ("using __ReadmeSampleA = X.Two;", "[assembly: __ReadmeSampleA]")),
            (("global using A = T;", "[assembly: B(A = 1, C = A.D)] class T { }"),
             ("using __ReadmeSampleA = global::ReadmeSamples.Sample001.T;", "[assembly: B(A = 1, C = __ReadmeSampleA.D)]")),
            (("using unsafe @A = int*;", '[assembly: B($"{nameof(@A.B)} A", nameof(A))]'), ("using unsafe @__ReadmeSampleA = int*;", '[assembly: B($"{nameof(@__ReadmeSampleA.B)} A", nameof(A))]')),
            (("using AAttribute = X.Two;", "[assembly: A, B(typeof(A))]"), ("using __ReadmeSampleAAttribute = X.Two;", "[assembly: __ReadmeSampleA, B(typeof(A))]")),
        ):
            for others in (("global using A = X.One; global using AAttribute = X.One;",), ()), ((), ("global using A = X.One; global using AAttribute = X.One;",)):
                with self.subTest(using=using, others=others):
                    text = _render((using, attribute), others[0] or ("Run();",), prelude=others[1])[0]
                    top, inside = text.split("\nnamespace ")
                    self.assertEqual([line for line in _usings(top) if not line.startswith("using global::")], [using_then])
                    self.assertEqual(_usings(inside), [using.removeprefix("global ").replace(" T;", " global::ReadmeSamples.Sample001.T;")])
                    self.assertIn(f"\n{attribute_then}\n", top)

    def test_an_assembly_attribute_with_the_same_alias_as_a_global_one_keeps_it(self):
        text = _render(("global using A = X.One;",), ("using A = X.One;", "[assembly: A]"))[1]
        self.assertIn("\n[assembly: A]\n", text)
        self.assertEqual(_usings(text), [])

    def test_the_other_name_of_an_alias_comes_after_the_global_usings(self):
        text = _render(("global using A = X.One;",), ("global using A = X.Two;", "global using Y;", "[assembly: A]"))[1]
        self.assertEqual(_usings(text), ["global using Y;", "using __ReadmeSampleA = X.Two;", "using A = X.Two;"])

    def test_an_alias_of_an_earlier_attribute_is_the_same_one_by_another_name(self):
        # The first and the last one are X.Two, the second is X.One.
        texts = _render(("using A = X.Two;", "[assembly: A]"), ("global using A = X.One;", "[assembly: A]"), ("using A = X.Two;", "[assembly: A]"))
        self.assertEqual([[line for line in text.split("\n") if "assembly:" in line] for text in texts], [["[assembly: __ReadmeSampleA]"], ["[assembly: A]"], []])

    def test_an_alias_that_no_other_sample_has_as_a_global_one_stays_at_the_top(self):
        for samples in (
            (("global using A = T;", "class T { }"), ("using A = X.T;",)),
            (("using A = X.One;",), ("using A = X.Two;",)),
            # The compiler reports this, as it would in the project of a consumer.
            (("Run();",), ("global using A = X.One;", "using A = X.Two;")),
            (("Run();",), ("using D = X.Other;",)),
        ):
            with self.subTest(samples=samples):
                text = _render(*samples, prelude=("using D = X.D;", "namespace ReadmeSamples;", "class P { }"))[1]
                top = [line for line in _usings(text[:text.index("\nnamespace ")]) if line != "using global::ReadmeSamples;"]
                self.assertEqual(top, [line for line in samples[1] if "using" in line])
        # The target counts with its full name.
        shared = _render(("global using A = P;",), ("using A = ReadmeSamples.P;",), prelude=("namespace ReadmeSamples;", "class P { }"))
        self.assertEqual([_usings(text) for text in shared], [["global using A = global::ReadmeSamples.P;"], []])

    def test_a_global_alias_is_in_one_sample_only(self):
        alias = "using A = X.One;"
        texts = _render((alias, "global using Y;"), (f"global {alias}", "global using Y;"), ("global  using  A =X.One; // again", "using Z;"), ("global using A = X.Two;",),
                        (f"global {alias} global using B = X.B;",), prelude=("global using C = X.C;",))
        self.assertEqual([_usings(text) for text in texts], [["global using Y;"], [f"global {alias}", "global using Y;"], ["using Z;"], ["using A = X.Two;"],
                                                             ["global using B = X.B;"]])
        self.assertEqual(_usings(_render(("using C = X.C;", "using Z;"), prelude=("global using C = X.C;",))[0]), ["using Z;"])
        self.assertEqual(_usings(_render((alias,), (alias,))[1]), [alias])

    def test_what_follows_an_assembly_attribute_on_its_line_goes_to_the_sample(self):
        for lines, parts in (
            (["[assembly: A(My.T.V)] namespace My { class T { } } // c"],
             [("assembly", 0, ["[assembly: A(My.T.V)]"]), ("type", 0, [" " * 21 + " namespace My { class T { } } // c"])]),
            (["[assembly: A(", "  \"]\", B[1])] class T", "{", "}"],
             [("assembly", 0, ["[assembly: A(", "  \"]\", B[1])]"]), ("type", 1, [" " * 13 + " class T", "{", "}"])]),
            (["  [assembly: A] [module: B] // c", "#nullable enable // [", "int a = 1;"],
             [("assembly", 0, ["  [assembly: A]"]), ("assembly", 0, [" " * 15 + " [module: B] // c", "#nullable enable // ["]), ("statements", 2, ["int a = 1;"])]),
            (["[assembly: A] namespace My;", "class T { }"], [("assembly", 0, ["[assembly: A]"]), ("file", 0, [" " * 13 + " namespace My;", "class T { }"])]),
            (["[assembly: A(", "#pragma warning disable X // ]", ")]", "class T { }"],
             [("assembly", 0, ["[assembly: A(", "#pragma warning disable X // ]", ")]"]), ("type", 3, ["class T { }"])]),
        ):
            with self.subTest(lines=lines):
                self.assertEqual(_kinds(*lines)[1], parts)

    def test_a_namespace_on_the_line_of_an_assembly_attribute_is_one_of_the_sample(self):
        self.assertEqual(rs.render(_sample("[assembly: A(My.T.V)] namespace My;", "class T { }"), 1).split("\n")[1:-1], [
            '#line 10 "README.md"', "[assembly: A(global::ReadmeSamples.Sample001.My.T.V)]", "#line default",
            '#line 10 "README.md"', " " * 22 + "namespace ReadmeSamples.Sample001.My;", "class T { }", "#line default"])

    def test_a_sample_has_the_lines_that_compile_with_its_symbols(self):
        sample = _sample("#define Y", "#if X && Y // c", "using X;", "[assembly: A]", "class T { }", "#else", "#undef Z", "int a = 1;", "#endif")
        self.assertEqual(rs.render(sample, 1).split("\n")[1:-1], [
            '#line 10 "README.md"', "#if X", "#error The check of the README samples takes X as not defined, unlike this project", "#endif", "#line default",
            '#line 10 "README.md"', "#define Y", '#line 16 "README.md"', "#undef Z", "#line default", "namespace ReadmeSamples.Sample001", "{",
            "public partial class __ReadmeSample : global::ReadmeSamples.Prelude", "{", "public async global::System.Threading.Tasks.Task __ReadmeSampleAsync()", "{",
            '#line 17 "README.md"', "int a = 1;", "", "#line default", "}", "}", "}"])
        self.assertEqual(rs.render(sample.with_symbols({"X"}), 1).split("\n")[1:-1], [
            '#line 10 "README.md"', "#if !X", "#error The check of the README samples takes X as defined, unlike this project", "#endif", "#line default",
            '#line 10 "README.md"', "#define Y", '#line 12 "README.md"', "using X;", "#line default", "using global::ReadmeSamples.Sample001;",
            '#line 13 "README.md"', "[assembly: A]", "#line default", "namespace ReadmeSamples.Sample001", "{",
            '#line 14 "README.md"', "class T { }", "#line default", "}"])

    def test_with_symbols_keeps_the_rest_of_the_sample(self):
        sample = rs.Sample("README.md", 5, ["#if A", "a", "#endif"], "C:/README.md", ["NUnit"]).with_symbols(["A"])
        self.assertEqual((sample.readme, sample.first_line, sample.lines, sample.source, sample.words),
                         ("README.md", 5, ["", "a", ""], "C:/README.md", {"nunit"}))

    def test_the_symbols_of_a_target_framework_are_those_of_the_sdk(self):
        # What `dotnet build -c Release` of the .NET 11 SDK passes to the compiler for net10.0.
        net10 = ("TRACE;RELEASE;NET;NET10_0;NETCOREAPP;NET5_0_OR_GREATER;NET6_0_OR_GREATER;NET7_0_OR_GREATER;NET8_0_OR_GREATER;NET9_0_OR_GREATER;"
                 "NET10_0_OR_GREATER;NETCOREAPP1_0_OR_GREATER;NETCOREAPP1_1_OR_GREATER;NETCOREAPP2_0_OR_GREATER;NETCOREAPP2_1_OR_GREATER;"
                 "NETCOREAPP2_2_OR_GREATER;NETCOREAPP3_0_OR_GREATER;NETCOREAPP3_1_OR_GREATER").split(";")
        self.assertEqual(rs.symbols_of("net10.0"), set(net10))
        self.assertEqual(rs.symbols_of("net11.0"), {*net10, "NET11_0", "NET11_0_OR_GREATER"} - {"NET10_0"})
        self.assertEqual(rs.symbols_of("net10.0-windows"), set(net10))
        for other in ("net48", "netstandard2.0", "netcoreapp3.1"):
            self.assertEqual(rs.symbols_of(other), {"TRACE", "RELEASE"})

    def test_a_line_that_is_left_out_is_empty(self):
        text = rs.render(_sample("public int A => 1;", "// between", "", "#nullable enable"), 1)
        self.assertIn('#line 10 "README.md"\npublic int A => 1;\n\n\n#nullable enable\n#line default', text)

    def test_an_assembly_attribute_counts_only_where_it_compiles(self):
        samples = (("#define X", "#if !X", '[assembly: A("x")]', "#endif"), ("#if !X", '[assembly: A("x")]', "#endif"), ('[assembly: A("x")]',))
        self.assertEqual(['[assembly: A("x")]' in text for text in _render(*samples)], [False, True, False])

    def test_file_scoped_namespace_is_a_file_of_its_own_with_a_prefix(self):
        text = rs.render(_sample("using X;", "namespace My; // tests", "public class T { }"), 1)
        self.assertIn('#line 11 "README.md"\nnamespace ReadmeSamples.Sample001.My; // tests\npublic class T { }\n#line default', text)
        self.assertIn("namespace ReadmeSamples.Sample002.My;", rs.render(_sample("namespace My;", "class T { }"), 2))


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = self._td.name
        self.addCleanup(self._td.cleanup)

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    SMOKE = "Demo.TUnit.SmokeTest net10.0"

    def smoke(self, xml, name="Demo.TUnit.SmokeTest"):
        self.write(f"tests/{name}/{name}.csproj", xml)
        return ET.fromstring(xml)

    def repository(self):
        self.write("README.md", "```csharp\nawait Run();\n```\n```csharp no-compile\nx\n```\n")
        self.write("src/Demo/README.md", "```csharp\npublic class T { }\n```\n")
        self.write("tests/Demo.TUnit.SmokeTest/Demo.TUnit.SmokeTest.csproj",
                   '<Project><ItemGroup><PackageReference Include="TUnit" Version="1.83.0" />'
                   '<PackageReference Include="Demo.TUnit" Version="$(SmokePackageVersion)" /></ItemGroup></Project>')
        self.write("tests/Demo.TUnit.SmokeTest/NuGet.config", "<configuration />")

    def test_package_references_take_the_packed_version(self):
        smoke = ET.fromstring('<Project><ItemGroup><PackageReference Include="TUnit" Version="1.83.0" />'
                              '<PackageReference Include="Demo" Version="$(SmokePackageVersion)" />'
                              '<PackageReference Include="Demo.TUnit" Version="$(SmokePackageVersion)" />'
                              '<PackageReference Include="DemoOther" Version="2.0.0" /></ItemGroup></Project>')
        self.assertEqual(rs.package_references(smoke, "Demo", "1.2.3"),
                         [(None, "TUnit", "1.83.0"), (None, "Demo", "1.2.3"), (None, "Demo.TUnit", "1.2.3"),
                          (None, "DemoOther", "2.0.0")])

    def test_a_package_reference_can_have_its_version_in_an_element(self):
        smoke = ET.fromstring('<Project><ItemGroup><PackageReference Include="TUnit"><Version>1.83.0</Version></PackageReference>'
                              '<PackageReference Include="Other" /></ItemGroup></Project>')
        self.assertEqual(rs.package_references(smoke, "Demo", "1.2.3"), [(None, "TUnit", "1.83.0"), (None, "Other", "")])

    def test_a_package_reference_that_changes_another_one_is_an_error(self):
        for action in ("Update", "Remove"):
            smoke = ET.fromstring(f'<Project><ItemGroup><PackageReference {action}="TUnit" Version="1.83.0" /></ItemGroup></Project>')
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "^it updates or removes a package reference"):
                rs.package_references(smoke, "Demo", "1.2.3")

    def test_framework_conditions_kept_and_other_conditions_dropped(self):
        net10 = "'$(TargetFramework)' == 'net10.0'"
        net11 = "'$(TargetFramework)' == 'net11.0'"
        smoke = ET.fromstring(f'''<Project>
  <ItemGroup><PackageReference Include="TUnit" Version="1.83.0" /></ItemGroup>
  <ItemGroup Condition="{net10}"><PackageReference Include="Lib" Version="10.0.1" /></ItemGroup>
  <ItemGroup Condition="{net11}"><PackageReference Include="Lib" Version="11.0.0" /></ItemGroup>
  <ItemGroup><PackageReference Include="Other" Version="2.0.0" Condition="{net11}" /></ItemGroup>
  <ItemGroup Condition="'$(ArtifactsLocalFeedExists)' == 'true'">
    <PackageReference Include="Demo.TUnit" Version="$(SmokePackageVersion)" />
  </ItemGroup>
</Project>''')
        references = rs.package_references(smoke, "Demo", "1.2.3")
        self.assertEqual(references, [(None, "TUnit", "1.83.0"), (net10, "Lib", "10.0.1"), (net11, "Lib", "11.0.0"),
                                      (net11, "Other", "2.0.0"), (None, "Demo.TUnit", "1.2.3")])
        text = rs.project(smoke, "Demo", "1.2.3", "net10.0 net11.0", "TUnit")
        self.assertIn('  <ItemGroup>\n    <PackageReference Include="TUnit" Version="1.83.0" />\n'
                      '    <PackageReference Include="Demo.TUnit" Version="1.2.3" />\n  </ItemGroup>', text)
        self.assertIn(f'  <ItemGroup Condition="{net10}">\n    <PackageReference Include="Lib" Version="10.0.1" />\n'
                      '  </ItemGroup>', text)
        self.assertIn(f'  <ItemGroup Condition="{net11}">\n    <PackageReference Include="Lib" Version="11.0.0" />\n'
                      '    <PackageReference Include="Other" Version="2.0.0" />\n  </ItemGroup>', text)
        self.assertNotIn("ArtifactsLocalFeedExists", text)

    def test_conditions_on_the_native_publish_are_kept(self):
        native = "'$(PublishAot)' == 'true'"
        smoke = ET.fromstring(f'''<Project>
  <ItemGroup Condition="{native}"><PackageReference Include="NUnitLite" Version="5.1.0" /></ItemGroup>
  <ItemGroup>
    <PackageReference Include="NUnit" Version="5.1.0" />
    <PackageReference Include="Lib" Version="1.0.0" Condition="'$(TargetFramework)' == 'net10.0' and {native.replace(' ', '')}" />
    <PackageReference Include="NUnit3TestAdapter" Version="6.3.0" Condition="{native.replace('==', '!=')}" />
  </ItemGroup>
</Project>''')
        both = f"'$(TargetFramework)' == 'net10.0' and {native.replace(' ', '')}"
        self.assertEqual(rs.package_references(smoke, "Demo", "1.2.3"),
                         [(native, "NUnitLite", "5.1.0"), (None, "NUnit", "5.1.0"), (both, "Lib", "1.0.0"),
                          (native.replace("==", "!="), "NUnit3TestAdapter", "6.3.0")])
        self.assertIn(f'  <ItemGroup Condition="{native}">\n    <PackageReference Include="NUnitLite" Version="5.1.0" />\n  </ItemGroup>',
                      rs.project(smoke, "Demo", "1.2.3", "net10.0", "NUnit"))

    def test_a_condition_can_use_the_target_framework_in_any_way(self):
        for condition in ("$(TargetFramework.StartsWith('net10'))", "'$(targetframework)' == 'net10.0'", "'$( TargetFramework )' == 'net10.0'",
                          "$([MSBuild]::IsTargetFrameworkCompatible('$(TargetFramework)', 'net11.0'))", "'$(PublishAot.ToLower())' == 'true'"):
            with self.subTest(condition=condition):
                smoke = ET.fromstring(f'<Project><ItemGroup Condition="{condition}"><PackageReference Include="Lib" Version="1.0.0" /></ItemGroup></Project>')
                self.assertEqual(rs.package_references(smoke, "Demo", "1.2.3"), [(condition, "Lib", "1.0.0")])

    def test_group_and_item_framework_conditions_both_apply(self):
        net10 = "'$(TargetFramework)' == 'net10.0'"
        not11 = "'$(TargetFramework)' != 'net11.0'"
        smoke = ET.fromstring(f'''<Project>
  <ItemGroup Condition="{net10}"><PackageReference Include="Lib" Version="10.0.1" Condition="{not11}" /></ItemGroup>
</Project>''')
        self.assertEqual(rs.package_references(smoke, "Demo", "1.2.3"), [(f"({net10}) and ({not11})", "Lib", "10.0.1")])

    def test_entities_in_values_are_quoted_again(self):
        smoke = ET.fromstring('''<Project>
  <ItemGroup Condition="'$(TargetFramework)' == 'net10.0' and '$(X)' &lt; '2'">
    <PackageReference Include="A&amp;B" Version="[1.0,2.0)" />
  </ItemGroup>
</Project>''')
        references = rs.package_references(smoke, "Demo", "1.2.3")
        self.assertEqual(references, [("'$(TargetFramework)' == 'net10.0' and '$(X)' < '2'", "A&B", "[1.0,2.0)")])
        group = ET.fromstring(rs.project(smoke, "Demo", "1.2.3", "net10.0", "TUnit")).find("ItemGroup[@Condition]")
        self.assertEqual(group.get("Condition"), "'$(TargetFramework)' == 'net10.0' and '$(X)' < '2'")
        self.assertEqual(group.find("PackageReference").attrib, {"Include": "A&B", "Version": "[1.0,2.0)"})

    def test_project_lists_frameworks_references_and_the_prelude(self):
        smoke = ET.fromstring('<Project><ItemGroup><PackageReference Include="TUnit" Version="1.83.0" /></ItemGroup></Project>')
        text = rs.project(smoke, "Demo", "1.2.3", "net10.0 net11.0", "TUnit")
        self.assertTrue(text.startswith('<Project Sdk="Microsoft.NET.Sdk">\n'))
        self.assertIn("<Nullable>enable</Nullable>", text)
        self.assertIn("<WarningsAsErrors>$(WarningsAsErrors);nullable;CS0612;CS0618</WarningsAsErrors>", text)
        self.assertIn("<TargetFrameworks>net10.0;net11.0</TargetFrameworks>", text)
        self.assertIn('<PackageReference Include="TUnit" Version="1.83.0" />', text)
        self.assertIn('    <Compile Include="*.cs" />\n    <Compile Include="./$(TargetFramework)/*.cs" />\n', text)
        for name in ("ReadmeSamples.Prelude.cs", "ReadmeSamples.Prelude.TUnit.cs"):
            self.assertIn(f"""<Compile Include="../../{name}" Condition="Exists('../../{name}')" />\n""", text)

    def test_project_takes_what_makes_a_test_project_of_its_framework(self):
        smoke = ET.fromstring('''<Project Sdk="MSTest.Sdk/4.5.3">
  <PropertyGroup><AssemblyName>Smoke.Consumer</AssemblyName><OutputType>Exe</OutputType></PropertyGroup>
  <PropertyGroup><EnableNUnitRunner>true</EnableNUnitRunner></PropertyGroup>
  <PropertyGroup Condition="'$(PublishAot)' == 'true'"><EnableNUnitRunner>false</EnableNUnitRunner></PropertyGroup>
  <PropertyGroup><OutputType Condition="'$(PublishAot)' == 'true'">Library</OutputType></PropertyGroup>
</Project>''')
        text = rs.project(smoke, "Demo", "1.2.3", "net10.0", "MSTest")
        self.assertTrue(text.startswith('<Project Sdk="MSTest.Sdk/4.5.3">\n'))
        self.assertIn("    <OutputType>Exe</OutputType>\n    <EnableNUnitRunner>true</EnableNUnitRunner>\n"
                      "    <AssemblyName>ReadmeSamples</AssemblyName>\n", text)
        self.assertEqual(text.count("OutputType"), 2)
        self.assertEqual(text.count("EnableNUnitRunner"), 2)

    def test_project_takes_the_sdk_in_every_form(self):
        element = '  <Sdk Name="MSTest.Sdk" Version="4.5.3" />\n'
        for project, expected in (
            ("<Project><Sdk Name='MSTest.Sdk' Version='4.5.3' /></Project>", "<Project>\n" + element),
            ("<Project Sdk='My.Sdk/1.0.0'><Sdk Name='MSTest.Sdk' Version='4.5.3' /></Project>", '<Project Sdk="My.Sdk/1.0.0">\n' + element),
            ("<Project><Import Project='Sdk.props' /></Project>", '<Project Sdk="Microsoft.NET.Sdk">\n'),
        ):
            with self.subTest(project=project):
                lines = rs.project(ET.fromstring(project), "Demo", "1.2.3", "net10.0", "MSTest").splitlines(keepends=True)
                self.assertEqual("".join(lines[:1] + lines[2:lines.index("  <PropertyGroup>\n")]), expected)

    def test_project_takes_no_import_of_an_sdk(self):
        # Its condition can use any property of the smoke test project, which the generated one does not have.
        for content in ("<Import Project='Sdk.props' Sdk='MSTest.Sdk' Version='4.5.3' />", "<ImportGroup><Import Project='Sdk.targets' Sdk='A' /></ImportGroup>",
                        "<Import Project='Sdk.props' Sdk='Microsoft.NET.Sdk.Web' Condition='false' />"):
            with self.subTest(content=content), self.assertRaisesRegex(ValueError, "^it imports an SDK"):
                rs.project(ET.fromstring(f"<Project Sdk='Microsoft.NET.Sdk'>{content}</Project>"), "Demo", "1.2.3", "net10.0", "MSTest")

    def test_readmes_are_the_root_and_the_package_readmes(self):
        self.repository()
        self.assertEqual(rs.readmes(self.root), ["README.md", "src/Demo/README.md"])

    def test_no_readme(self):
        self.assertEqual(rs.readmes(self.root), [])

    def test_write_creates_the_project(self):
        self.repository()
        self.write("tests/.readme-samples/Stale.cs", "old")
        self.assertEqual(rs.write(self.root, "Demo", "1.2.3", {"TUnit": "net10.0"}), ({"TUnit": 2}, 1))
        output = os.path.join(self.root, "tests", ".readme-samples")
        self.assertEqual(sorted(os.listdir(output)), [".editorconfig", "NuGet.config", "TUnit"])
        self.assertEqual(sorted(os.listdir(os.path.join(output, "TUnit"))), ["Prelude.cs", "ReadmeSamples.csproj", "net10.0"])
        self.assertEqual(sorted(os.listdir(os.path.join(output, "TUnit", "net10.0"))), ["Namespaces.cs", "Sample001.cs", "Sample002.cs"])
        with open(os.path.join(output, "TUnit", "net10.0", "Sample001.cs"), encoding="utf-8") as handle:
            source = os.path.abspath(os.path.join(self.root, "README.md")).replace(os.sep, "/")
            self.assertIn(f'#line 2 "{source}"', handle.read())
        with open(os.path.join(output, ".editorconfig"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "root = true\n")

    def test_the_settings_of_the_repository_do_not_count(self):
        # A reader has the default settings of the analyzers, and sees what the repository turns off for itself.
        text = rs.project(ET.fromstring("<Project />"), "XAssertions", "1.0.0", "net10.0", "TUnit")
        for setting in ("<AnalysisLevel>latest<", "<NoWarn>1701;1702<", "<DiscoverGlobalAnalyzerConfigFiles>false<", "<EnforceCodeStyleInBuild>false<",
                        "<TreatWarningsAsErrors>false<"):
            self.assertIn(setting, text)

    def test_the_types_and_aliases_of_the_preludes(self):
        self.repository()
        self.write("README.md", "```csharp\nusing A = X.One;\nusing S = Shared;\nusing N = New;\nusing O = OnlyNUnit;\nusing Shared.App;\n```\n")
        self.write("tests/ReadmeSamples.Prelude.cs", "\ufeffglobal using A = X.One;\nnamespace ReadmeSamples;\nclass Shared { }\n#if NET11_0\nclass New { }\n#endif\n")
        self.write("tests/ReadmeSamples.Prelude.TUnit.cs", "namespace ReadmeSamples.Shared.App { }\n")
        self.write("tests/ReadmeSamples.Prelude.NUnit.cs", "namespace ReadmeSamples { class OnlyNUnit { } }\n")
        rs.write(self.root, "Demo", "1.2.3", {"TUnit": "net10.0 net11.0"})
        for target_framework, new in (("net10.0", "New"), ("net11.0", "global::ReadmeSamples.New")):
            folder = os.path.join(self.root, rs.OUTPUT, "TUnit", target_framework)
            with open(os.path.join(folder, "Sample001.cs"), encoding="utf-8") as sample, open(os.path.join(folder, "Namespaces.cs"), encoding="utf-8") as namespaces:
                self.assertEqual(_usings(sample.read()), ["using S = global::ReadmeSamples.Shared;", f"using N = {new};", "using O = OnlyNUnit;",
                                                          "using Shared.App; using global::ReadmeSamples.Shared.App;"])
                self.assertIn("\nnamespace Shared.App { }\n", namespaces.read())

    def test_every_target_framework_has_its_own_files(self):
        self.repository()
        self.write("README.md", "```csharp\n#if NET11_0_OR_GREATER\n[assembly: A]\nNew();\n#else\nOld();\n#endif\n```\n```csharp\n[assembly: A]\n```\n")
        rs.write(self.root, "Demo", "1.2.3", {"TUnit": "net10.0 net11.0"})
        found = []
        for name in ("net10.0/Sample001", "net10.0/Sample002", "net11.0/Sample001", "net11.0/Sample002"):
            with open(os.path.join(self.root, "tests", ".readme-samples", "TUnit", *f"{name}.cs".split("/")), encoding="utf-8") as handle:
                lines = handle.read().split("\n")
            found.append([line for line in ("[assembly: A]", "New();", "Old();") if line in lines])
        self.assertEqual(found, [["Old();"], ["[assembly: A]"], ["[assembly: A]", "New();"], []])

    def test_a_sample_that_names_test_frameworks_compiles_in_those_only(self):
        self.repository()
        for name in ("Demo.NUnit.SmokeTest", "Demo.Xunit.Aot.SmokeTest"):
            self.smoke("<Project />", name)
            self.write(f"tests/{name}/NuGet.config", "<configuration />")
        self.write("README.md", "```csharp\nEvery();\n```\n```csharp nunit\nOne();\n```\n```cs Xunit.Aot title NUnit\nTwo();\n```\n"
                                "```csharp Xunit\nUnknown();\n```\n```csharp NUnit no-compile\nx\n```\n")
        tests = {"TUnit": "net10.0", "NUnit": "net11.0", "Xunit.Aot": "net10.0"}
        self.assertEqual(rs.write(self.root, "Demo", "1.2.3", tests), ({"TUnit": 3, "NUnit": 5, "Xunit.Aot": 4}, 1))

        def text_of(framework):
            folder = os.path.join(self.root, "tests", ".readme-samples", framework)
            text = ""
            for path, _, file_names in os.walk(folder):
                for file_name in file_names:
                    with open(os.path.join(path, file_name), encoding="utf-8") as handle:
                        text += handle.read()
            return text

        for framework, calls in (("TUnit", "Every Unknown"), ("NUnit", "Every One Two Unknown"), ("Xunit.Aot", "Every Two Unknown")):
            text = text_of(framework)
            for call in ("Every", "One", "Two", "Unknown"):
                self.assertEqual(f"{call}();" in text, call in calls.split(), f"{call} in {framework}")
        self.assertIn("<TargetFrameworks>net11.0</TargetFrameworks>", text_of("NUnit"))
        self.assertIn("ReadmeSamples.Prelude.Xunit.Aot.cs", text_of("Xunit.Aot"))

    def test_smoke_tests_reads_a_line_per_project(self):
        self.assertEqual(rs.smoke_tests("Demo", "Demo.TUnit.SmokeTest net10.0 net11.0\nDemo.Xunit.Aot.SmokeTest net11.0\n"),
                         {"TUnit": "net10.0 net11.0", "Xunit.Aot": "net11.0"})

    def test_smoke_tests_rejects_anything_else(self):
        for projects in ("", "net10.0;net11.0", "Demo.TUnit.SmokeTest", "Demo.SmokeTest net10.0", "Other.TUnit.SmokeTest net10.0",
                         "Demo.TUnit.Tests net10.0"):
            with self.subTest(projects), self.assertRaises(ValueError):
                rs.smoke_tests("Demo", projects)

    def test_main_prints_the_counts(self):
        self.repository()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rs.main(["readme_samples.py", "Demo", "1.2.3", self.SMOKE, self.root]), 0)
        self.assertIn("README samples written to ", out.getvalue())
        self.assertIn(": 2 for TUnit; ", out.getvalue())
        self.assertIn("1 block(s) marked no-compile", out.getvalue())

    def test_main_defaults_to_the_current_directory(self):
        self.repository()
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rs.main(["readme_samples.py", "Demo", "1.2.3", self.SMOKE]), 0)
        finally:
            os.chdir(cwd)

    def test_main_fails_on_an_unclosed_fence(self):
        self.repository()
        self.write("src/Demo/README.md", "# Demo\n\n```csharp\nvar a = 1;\n``` text\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            # A distinct code, which the workflow fails on in report mode as well as in enforce mode.
            self.assertEqual(rs.main(["readme_samples.py", "Demo", "1.2.3", self.SMOKE, self.root]), 3)
        self.assertTrue(out.getvalue().startswith("FAIL src/Demo/README.md:3: this code block is never closed"))

    def test_main_names_the_smoke_test_project_that_imports_an_sdk(self):
        self.repository()
        name = "Demo.TUnit.SmokeTest"
        self.write(f"tests/{name}/{name}.csproj", '<Project><Import Project="Sdk.props" Sdk="A" /></Project>')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(rs.main(["readme_samples.py", "Demo", "1.2.3", self.SMOKE, self.root]), 2)
        self.assertIn(f"readme_samples.py: tests/{name}/{name}.csproj: it imports an SDK", out.getvalue())

    def test_main_with_wrong_arguments_prints_usage(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rs.main(["readme_samples.py", "Demo"]), 2)
            self.assertEqual(rs.main(["readme_samples.py", "Demo", "1.2.3", "net10.0", self.root]), 2)

    def test_runs_as_a_program(self):
        self.repository()
        with mock.patch.object(sys, "argv", ["readme_samples.py", "Demo", "1.2.3", self.SMOKE, self.root]), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as raised:
            runpy.run_path(rs.__file__, run_name="__main__")
        self.assertEqual(raised.exception.code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
