"""Unit tests for csharp_names.py. Run with: python -m unittest discover -s scripts -v"""

import unittest

import csharp_names as names
import csharp_text


def _declared(*codes):
    return names.Declared(csharp_text.masked(code, directives=False) for code in codes)


def _leading(text):
    return names.leading(text, csharp_text.masked(text))


def _scopes(*declarations):
    """A namespace S1, S2, ... for each of the declarations."""
    return [(_declared(code), f"S{number}") for number, code in enumerate(declarations, 1)]


def _full(text, *declarations, namespaces=False):
    return names.full_names(text, csharp_text.masked(text), _scopes(*declarations), namespaces)


class DeclaredTests(unittest.TestCase):
    def test_every_kind_of_type(self):
        for code in ("class T { }", "public sealed class T<X> : B where X : class, new() { }", "struct T;", "interface T { }", "enum T { A }", "record T(int A);",
                     "record class T;", "readonly record struct T(int A);", "union T(A, B);", "class @T { }", "[A(1)] class T { }", "class\nT { }",
                     "delegate void T();", "delegate (int A, int B) T<X>((int, int) a) where X : new();", "delegate void T<X, Y>(int where) where X : class where Y : X;",
                     "delegate (int A, int where) T(int where);", "delegate where T(where a);", "delegate List<int> @T(int a = 3);",
                     "class T<X> where X : struct where Y : class { }"):
            with self.subTest(code=code):
                self.assertEqual((set(_declared(code).types), _declared(code).namespaces), ({"T"}, set()))

    def test_the_number_of_type_parameters(self):
        found = _declared("class A; class A<X> where X : List<int> { class B<Y, Z>; } record C<[D(1, 2)] X>(List<int> Y); delegate E<int, int> E<in X, out Y>(X x);")
        self.assertEqual(found.types, {"A": {0, 1}, "A.B": {2}, "C": {1}, "E": {2}})
        self.assertEqual([names.arity(code) for code in ("", " ()", "<>", " < A >", "<,>", "<A<B, C>, (D, E), F[,]>", "< 1, 2)", "<A, B", ".B<C>")], [0, 0, 1, 1, 2, 3, 0, 0, 0])

    def test_what_is_no_declaration(self):
        for code in ("", "// class T { }", 'var a = "class T { }";', "#region class T", "typeof(A.record)", "delegate*<int, void> f;", "abstract delegate*<void> F();", "D d = delegate { Run(); };",
                     "D d = delegate (int a) { Run(); };", "var x = @class;", "delegate;", "delegate int a;", "delegate a);", "delegate (int a);", "}} }"):
            with self.subTest(code=code):
                self.assertEqual((set(_declared(code).types), _declared(code).namespaces), (set(), set()))

    def test_a_name_has_the_scopes_around_it(self):
        found = _declared("namespace My.App { namespace Inner { class A { enum B { X } } } struct C; class D { D() { if (x is { }) { } } record E; } } class F { }")
        self.assertEqual(set(found.types), {"My.App.Inner.A", "My.App.Inner.A.B", "My.App.C", "My.App.D", "My.App.D.E", "F"})
        self.assertEqual(found.namespaces, {"My", "My.App", "My.App.Inner"})

    def test_an_anonymous_method_closes_its_own_braces(self):
        self.assertEqual(_declared("class A { D d = delegate { Run(); }; class B { } } class C { }").types.keys(), {"A", "A.B", "C"})

    def test_a_method_declares_no_types(self):
        self.assertEqual(_declared("class A { void M() { union B = default; } class C; }").types.keys(), {"A", "A.C"})

    def test_all_that_follows_a_file_scoped_namespace_is_in_it(self):
        found = _declared("namespace My . @event;\n#pragma warning disable X // {\nclass A { }\nclass B { }", "class C { }")
        self.assertEqual((set(found.types), found.namespaces), ({"My.event.A", "My.event.B", "C"}, {"My", "My.event"}))

    def test_a_closing_brace_too_many(self):
        self.assertEqual(_declared("} } class A { class B { } }").types.keys(), {"A", "A.B"})

    def test_what_a_namespace_declares(self):
        found = _declared("namespace R { class A { } namespace N { class B { } } } namespace Re { class C { } } class D { }").under("R")
        self.assertEqual((set(found.types), found.namespaces), ({"A", "N.B"}, {"N"}))

    def test_the_name_of_a_type(self):
        found = _declared("namespace My { class A { class B { } } }")
        self.assertEqual([name for name in ("My.A", "My.A.B", "My.A.Value", "A", "B", "My", "My.AB") if found.has_type(name)], ["My.A", "My.A.B", "My.A.Value"])
        self.assertEqual([name for name in ("A", "B", "A.Value", "My", "My.A", "AB") if found.has_short_name(name)], ["A", "B", "A.Value"])
        found = _declared("namespace My { class A<X, Y> { } }")
        self.assertEqual([(found.has_type("My.A", count), found.has_short_name("A", count)) for count in range(4)], [(False, False), (False, False), (True, True), (False, False)])
        self.assertEqual((found.has_type("My.A.B", 2), found.has_short_name("A.B", 2)), (False, False))


class LeadingTests(unittest.TestCase):
    def test_directives_and_usings_in_every_form(self):
        text = ("// using No;\n#pragma warning disable X // why\nusing A.B; using static C<(int, int)>; // using No;\n  global  using  D  =\n    List<int>;\n"
                "using unsafe E = int*; using @F = (int A, int B); using static unsafe I<int*[]>;\n#region \"r\"\nusing global::G;\n\nvar x = 1; using H;")
        found, end = _leading(text)
        self.assertEqual([(item.line, item.text, item.alias, item.is_global, item.is_static) for item in found], [
            (1, "#pragma warning disable X // why", None, False, False), (2, "using A.B;", None, False, False), (2, "using static C<(int, int)>;", None, False, True),
            (3, "using  D  =\n    List<int>;", "D", True, False), (5, "using unsafe E = int*;", "E", False, False), (5, "using @F = (int A, int B);", "@F", False, False),
            (5, "using static unsafe I<int*[]>;", None, False, True),
            (6, '#region "r"', None, False, False), (7, "using global::G;", None, False, False)])
        self.assertEqual([item.target and item.text[slice(*item.target)] for item in found],
                         [None, "A.B", "C<(int, int)>", "List<int>", "int*", "(int A, int B)", "I<int*[]>", None, "global::G"])
        self.assertEqual(text[end:], "\n\nvar x = 1; using H;")

    def test_what_is_no_using_directive(self):
        for text in ("using var x = new X();", "using X x = new();", "using (x);", "using (var x = new X()) { }", "using X", "usingX;", "await using var x = y;", "", "  \n"):
            with self.subTest(text=text):
                self.assertEqual(_leading(text), ([], 0))

    def test_a_directive_with_something_in_front_is_none(self):
        for text in ("/* c */ #define X", "using A; #define X", "/* a\n*/ #define X"):
            with self.subTest(text=text):
                self.assertEqual(_leading(text), ([], 0))
        found, end = _leading("using A;\nusing B; #define X\nusing C;")
        self.assertEqual(([item.text for item in found], end), (["using A;"], 9))

    def test_many_usings_on_a_line(self):
        self.assertEqual(len(_leading("using static X; " * 2000 + "var x = 1;")[0]), 2000)

    def test_the_same_alias(self):
        scopes = _scopes("class T { }", "class P { } class T { }")
        for text, target in (("using @A = X . @Y<int>;", "X.Y<int>"), ("global using A=X.Y<\nint>;", "X.Y<int>"), ("using A = X.Z;", "X.Z"),
                             ("using A = global :: X.Y<global::Z>;", "X.Y<Z>"), ("using A = T;", "S1.T"), ("using A = S1.T;", "S1.T"), ("using A = P;", "S2.P"),
                             ("using A = myglobal::X;", "myglobal::X")):
            with self.subTest(text=text):
                self.assertEqual(_leading(text)[0][0].same_alias(scopes), ("A", target))

    def test_an_alias_with_a_prefix(self):
        for text, expected in (("using A = B.A;", "using _A = B.A;"), ("using  @A=A;", "using  @_A=A;"), ("using unsafe A = A*;", "using unsafe _A = A*;")):
            with self.subTest(text=text):
                self.assertEqual(_leading(text)[0][0].with_prefix(text, "_"), expected)

    def test_a_directive_with_full_names(self):
        scopes = _scopes("namespace My.@event { class T { } } class H { }", "namespace My { } class H { } class P { }")
        for text, expected in (
            ("#error H", ("#error H", "")), ("using X;", ("using X;", "")), ("using H;", ("using H;", "")),
            ("using static H;", ("using static global::S1.H;", "")), ("using static P;", ("using static global::S2.P;", "")), ("using static My;", ("using static My;", "")),
            ("using A = My.@event;", ("using A = global::S1.My.@event;", "")), ("using A = My;", ("using A = global::S1.My;", "")),
            ("using My.@event;", ("using My.@event; using global::S1.My.@event;", "My.@event")),
            ("global using X;", ("global using X;", "")), ("global using static P;", ("global using static global::S2.P;", "")),
            # What the sample declares itself is for this sample only: another one can have the same line for its own.
            ("global using static H;", ("using static global::S1.H;", "")), ("global using A = List<H>;", ("using A = List<global::S1.H>;", "")),
            ("global using My;", ("using My; using global::S1.My; using global::S2.My;", "My")),
            ("using global::My;", ("using global::My; using global::S1.My; using global::S2.My;", "My")),
        ):
            with self.subTest(text=text):
                self.assertEqual(_leading(text)[0][0].with_full_names(scopes), expected)


class FullNamesTests(unittest.TestCase):
    def test_a_name_in_a_type_or_an_attribute(self):
        for text, expected in (
            ("T", "global::S1.T"), ("global::T", "global::S1.T"), ("global :: @T", "global::S1.@T"), ("List<T>", "List<global::S1.T>"), ("T[]", "global::S1.T[]"),
            ("My.T", "global::S1.My.T"), ("My . T.B", "global::S1.My . T.B"), ("X.T", "X.T"), ("X<int>.T", "X<int>.T"), ("X . T", "X . T"), ("My", "My"),
            ("x::T", "x::T"), ("TT", "TT"), ('"T"', '"T"'), ("/* T */ T", "/* T */ global::S1.T"), ("1T", "1T"),
            ("(T A, int T)", "(global::S1.T A, int T)"), ("(List<int> T, int[] T, int? T, (int, int) T, int* T)", "(List<int> T, int[] T, int? T, (int, int) T, int* T)"),
            ("(int, T)", "(int, global::S1.T)"), ("delegate*<ref T, T>", "delegate*<ref global::S1.T, global::S1.T>"),
            ("delegate*<in T, out T, ref readonly T>", "delegate*<in global::S1.T, out global::S1.T, ref readonly global::S1.T>"),
            ("[assembly: A(typeof(T), T = T.X, T: T.X)]", "[assembly: A(typeof(global::S1.T), T = global::S1.T.X, T: global::S1.T.X)]"),
            ("[assembly: A(x ? T.X : T.Y, (int)T.Z, new T[0], T.X == T.Y)]",
             "[assembly: A(x ? global::S1.T.X : global::S1.T.Y, (int)global::S1.T.Z, new global::S1.T[0], global::S1.T.X == global::S1.T.Y)]"),
        ):
            with self.subTest(text=text):
                self.assertEqual(_full(text, "class T { } namespace My { class T { } }"), expected)

    def test_a_keyword_is_a_name_with_an_at_sign_only(self):
        declarations = "class @int { class C { } } class @new { } class @typeof { }"
        for text, expected in (
            ("int", "int"), ("@int", "global::S1.@int"), ("List<int, @int>", "List<int, global::S1.@int>"), ("int.C", "int.C"), ("@int.C", "global::S1.@int.C"),
            ("new()", "new()"), ("typeof(@new)", "typeof(global::S1.@new)"), ("(@new @int, int @new)", "(global::S1.@new @int, int @new)"),
        ):
            with self.subTest(text=text):
                self.assertEqual(_full(text, declarations), expected)

    def test_an_attribute_goes_by_its_name_without_attribute(self):
        code = "class RetryAttribute { } namespace My { class LimitAttribute<T> { } class Plain { } } namespace Parallelize { } class Category { }"
        for text, expected in (
            ("[assembly: Retry]", "[assembly: global::S1.Retry]"), ("[assembly: RetryAttribute(1)]", "[assembly: global::S1.RetryAttribute(1)]"),
            ("[assembly: Parallelize, My.Limit<int>(2)]", "[assembly: Parallelize, global::S1.My.Limit<int>(2)]"), ("[assembly: A(1, Retry)]", "[assembly: A(1, Retry)]"),
            ("[assembly: A(typeof(Retry))]", "[assembly: A(typeof(Retry))]"), ("[assembly: My.Plain]", "[assembly: global::S1.My.Plain]"),
            # The class can be one that is no attribute, and then the attribute is another one.
            ("[assembly: Category(Category.Slow)]", "[assembly: Category(global::S1.Category.Slow)]"),
            ("[assembly: A(new[] { 1 }, Retry)]", "[assembly: A(new[] { 1 }, Retry)]"), ("[assembly: A<Retry, Category>, Retry]", "[assembly: A<Retry, global::S1.Category>, global::S1.Retry]"),
        ):
            with self.subTest(text=text):
                self.assertEqual(_full(text, code), expected)

    def test_a_namespace_counts_for_an_alias_only(self):
        self.assertEqual(_full("My.App", "namespace My.App { }"), "My.App")
        self.assertEqual(_full("My.App", "namespace My.App { }", namespaces=True), "global::S1.My.App")

    def test_the_number_of_type_arguments_counts(self):
        for text, expected in (("A", "A"), ("A<int>", "global::S1.A<int>"), ("A<>", "global::S1.A<>"), ("A<int, int>", "A<int, int>"), ("A<int>.B", "global::S1.A<int>.B"),
                               ("C", "global::S1.C"), ("C<A<C>>", "global::S1.C<global::S1.A<global::S1.C>>")):
            with self.subTest(text=text):
                self.assertEqual(_full(text, "class A<T> { } class C { } class C<T> { }"), expected)

    def test_the_first_scope_wins(self):
        self.assertEqual(_full("(T, P)", "class T { }", "class T { } class P { }"), "(global::S1.T, global::S2.P)")

    def test_the_names_that_can_be_a_type_of_a_scope(self):
        text = "[assembly: A(typeof(T), typeof(My.B), typeof(B), typeof(C), C = X.T), Retry]"
        scopes = _scopes("class T { } namespace My { class B { } class RetryAttribute { } } class Retry { } class A { }", "class C<X> { }")
        self.assertEqual(names.declared_names(text, scopes), {"T", "My.B", "B", "RetryAttribute"})

    def test_the_places_of_an_alias_in_attributes(self):
        for code, expected in (
            ("[assembly: A]", "[assembly: _A]"),
            ("[assembly: @A, B, A()]", "[assembly: @_A, B, _A()]"),
            ("[assembly: A.B(A.C, typeof(A<A>), (A)1, new A[1])]", "[assembly: _A.B(_A.C, typeof(_A<_A>), (_A)1, new _A[1])]"),
            ("[assembly: A . B, A::B, A :: B]", "[assembly: _A . B, _A::B, _A :: B]"),
            ("[module: B(A = 1, A: 2, X.A, X::A, global::A, global::A.B)]", None),
            ("[assembly: AX, XA, AAttribute]", None),
            # The name of the alias CAttribute is C for an attribute only.
            ("[assembly: C, CAttribute, C(typeof(C), typeof(CAttribute))]", "[assembly: _C, _CAttribute, _C(typeof(C), typeof(_CAttribute))]"),
            ("[assembly: @C, C.D, C::D]", None),
            # nameof gives the last name, so only that one has to stay.
            ("[assembly: B(nameof(A), nameof ( @A ), nameof(A.B), nameof(A::B), typeof(A), nameof(B) + (A)1)]",
             "[assembly: B(nameof(A), nameof ( @A ), nameof(_A.B), nameof(_A::B), typeof(_A), nameof(B) + (_A)1)]"),
            # A keyword is no name, also when an alias has the same one with an @.
            ("[assembly: B(int.X, int . X, @int . X)]", "[assembly: B(int.X, int . X, @_int . X)]"),
        ):
            with self.subTest(code=code):
                self.assertEqual(names.with_prefix(code, code, ["A", "CAttribute", "int"], "_"), expected or code)
        # Two aliases in one place: the compiler reports the attribute.
        self.assertEqual(names.with_prefix("[assembly: A]", "[assembly: A]", ["A", "AAttribute"], "_"), "[assembly: _A]")
        self.assertEqual(names.with_prefix("[assembly: A]", "[assembly: A]", [], "_"), "[assembly: A]")


if __name__ == "__main__":
    unittest.main()
