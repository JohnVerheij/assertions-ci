#!/usr/bin/env python3
"""Tests for csharp_text.py. Stdlib unittest only; run with: python -m unittest discover -s scripts -v"""
import unittest

import csharp_text

# C# text and the kind of each of its characters, as the C# compiler reads it: c is code, l a literal, / a line comment and
# * a block comment.
AS_THE_COMPILER = (
    ('var a = 1; // b "c"',
     "ccccccccccc////////"),
    ('F(/* a " */ 1, /**/ 2);',
     "cc*********cccc****cccc"),
    ("/* a\n// b\n*/ var c = 1;",
     "************ccccccccccc"),
    ('var a = "b \\" /* c\\\\" + "" + \'"\' + \'\\\'\';',
     "cccccccclllllllllllllcccllccclllcccllllc"),
    ('var a = @"b "" \\" + @"\n// c\n";',
     "cccccccclllllllllccclllllllllc"),
    ('var a = """b " // c""" + """"\n  """ #if\n  """";',
     "ccccccccllllllllllllllccclllllllllllllllllllllc"),
    ('var a = $"{F("(", \'"\', /* " */ 1):0 // b} {{" + $"{\n1 // c }\n}";',
     "cccccccclllllllllllllll*******lllllllllllllllcccllllll//////lllc"),
    ('var a = $"{(b ? $"{c["d"]}" : "/*")}" + $"{(x.Y /* e */)}" + $"{x::Y}";',
     "cccccccclllllllllllllllllllllllllllllcccllllllll*******lllccclllllllllc"),
    ('var a = $@"{F("/*")} "" \\" + @$"{new { B = "}" }}";',
     "ccccccccllllllllllllllllllccclllllllllllllllllllllc"),
    ('var a = $"""{b["c"]} " """ + $$"""{ {{d /* " */}} }""";',
     "ccccccccllllllllllllllllllccclllllllllll*******lllllllc"),
    ("#pragma warning disable A // it's \"\n  #nullable enable\nvar a = 'b';",
     "cccccccccccccccccccccccccc/////////cccccccccccccccccccccccccccclllc"),
)
# The same for text that does not compile, which has to reach the compiler as it is.
NOT_CLOSED = (
    ("a = \"b;\nc = 'd;\n1;", "cccc" + "lll" + "ccccc" + "lll" + "ccc"),
    ('a = "b\\', "cccc" + "lll"),
    ('@"a\n1;', "llllll"),
    ('"""a""\n1;', "llllll" + "ccc"),
    ('""" \na""\n1;', "lllllllllll"),
    ('$"{a\n1;', "lllllll"),
    # The start of a comment that never ends is code, so that nothing takes it for an empty line.
    ("a; /* b\nc", "ccccc" + "llll"),
)


class KindsTests(unittest.TestCase):
    def test_every_character_has_its_kind(self):
        for text, expected in (*AS_THE_COMPILER, *NOT_CLOSED, ("", ""), ("#region it's /* b\n#endregion", "c" * 28)):
            with self.subTest(text=text):
                self.assertEqual(csharp_text.kinds(text), expected)


if __name__ == "__main__":
    unittest.main()
