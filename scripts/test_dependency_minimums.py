"""Unit tests for dependency_minimums.py. Run with: python -m unittest discover -s scripts -v"""

from __future__ import annotations

import http.client
import io
import json
import lzma
import os
import runpy
import shutil
import sys
import tempfile
import unittest
import urllib.error
import zipfile
import zlib
from contextlib import redirect_stdout
from unittest import mock

import dependency_minimums as gate

NS = "http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"
TUNIT_LINE = "- **`TUnit.Assertions`** and **`TUnit.Core`** minimum versions raised from 1.85.0 to 1.90.2."


def nuspec(package_id: str, version: str, groups: dict[str, dict[str, str]]) -> str:
    """A .nuspec with one dependency group per target framework ('' for dependencies outside a group)."""
    parts = []
    for framework, dependencies in groups.items():
        entries = "".join(f'<dependency id="{dep}" version="{rng}" exclude="Build" />' for dep, rng in dependencies.items())
        parts.append(entries if framework == "" else f'<group targetFramework="{framework}">{entries}</group>')
    return (
        f'<?xml version="1.0" encoding="utf-8"?><package xmlns="{NS}"><metadata><id>{package_id}</id>'
        f"<version>{version}</version><dependencies>{''.join(parts)}</dependencies></metadata></package>"
    )


def adapter(version: str, tunit: str) -> str:
    deps = {"LogAssertions": f"[{version}, )", "TUnit.Assertions": f"[{tunit}, )", "TUnit.Core": f"[{tunit}, )"}
    return nuspec("LogAssertions.TUnit", version, {"net10.0": deps, "net11.0": deps})


def write_nupkg(folder: str, file_name: str, nuspec_xml: str | None) -> None:
    with zipfile.ZipFile(os.path.join(folder, file_name), "w") as archive:
        if nuspec_xml is not None:
            archive.writestr(file_name.rsplit(".", 2)[0] + ".nuspec", nuspec_xml)
        archive.writestr("lib/net10.0/X.dll", b"")


class FakeNuGet:
    """The flat container of a fake nuget.org: published versions and nuspecs per lower-case ID."""

    def __init__(self, versions: dict[str, list[str]], nuspecs: dict[tuple[str, str], str]):
        self.versions = versions
        self.nuspecs = nuspecs
        self.urls: list[str] = []

    def fetch(self, url: str) -> dict:
        self.urls.append(url)
        package = url.rstrip("/").split("/")[-2]
        return {"versions": self.versions.get(package, [])}

    def fetch_text(self, url: str) -> str:
        self.urls.append(url)
        *_, package, version, _ = url.split("/")
        return self.nuspecs[(package, version)]


def respond(body: bytes) -> mock.MagicMock:
    response = mock.MagicMock()
    response.__enter__.return_value = io.BytesIO(body)
    return response


class HttpTests(unittest.TestCase):
    def test_fetch_reads_json(self):
        with mock.patch("urllib.request.urlopen", return_value=respond(json.dumps({"versions": ["1.0.0"]}).encode())) as urlopen:
            self.assertEqual(gate.http_fetch("https://example.test/x/index.json"), {"versions": ["1.0.0"]})
        self.assertEqual(urlopen.call_args.args[0].get_header("User-agent"), "assertions-ci")

    def test_fetch_not_found_is_an_empty_version_list(self):
        error = urllib.error.HTTPError("https://example.test", 404, "Not Found", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=error):
            self.assertEqual(gate.http_fetch("https://example.test"), {"versions": []})

    def test_fetch_other_http_errors_propagate(self):
        error = urllib.error.HTTPError("https://example.test", 403, "Forbidden", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=error), self.assertRaises(urllib.error.HTTPError):
            gate.http_fetch("https://example.test")

    def test_a_temporary_failure_is_tried_again(self):
        error = urllib.error.HTTPError("https://example.test", 503, "Unavailable", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=[error, respond(b'{"versions": []}'), error, respond(b"<package />")]), \
                mock.patch.object(gate.http_retry.time, "sleep") as sleep, redirect_stdout(io.StringIO()):
            self.assertEqual(gate.http_fetch("https://example.test"), {"versions": []})
            self.assertEqual(gate.http_text("https://example.test"), "<package />")
        self.assertEqual(sleep.call_count, 2)

    def test_text_decodes_utf8_with_bom(self):
        with mock.patch("urllib.request.urlopen", return_value=respond((chr(0xFEFF) + "<package />").encode("utf-8"))):
            self.assertEqual(gate.http_text("https://example.test/x.nuspec"), "<package />")

    def test_listed_versions_normalizes(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return {"versions": ["0.8.0", "0.9.0-RC.1+build"]}

        self.assertEqual(gate.listed_versions(fetch, "https://flat.test/", "LogAssertions"), ["0.8.0", "0.9.0-rc.1"])
        self.assertEqual(calls, ["https://flat.test/logassertions/index.json"])
        self.assertEqual(gate.listed_versions(lambda url: {}, "https://flat.test", "X"), [])

    def test_listed_versions_rejects_a_response_that_is_not_a_version_list(self):
        for data in ([], {"versions": None}, {"versions": [1]}):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "did not return a list of versions"):
                gate.listed_versions(lambda url, data=data: data, "https://flat.test", "X")


class VersionTests(unittest.TestCase):
    def test_version_order(self):
        ordered = ["1.0.0-alpha", "1.0.0-alpha.2", "1.0.0-alpha.10", "1.0.0-alpha.beta", "1.0.0-rc.1", "1.0.0", "1.0.0.1",
                   "1.0.1", "1.90.2", "1.90.10", "10.0.0"]
        self.assertEqual(sorted(reversed(ordered), key=gate.version_key), ordered)

    def test_minimum_of_a_range(self):
        cases = {"1.2.0": "1.2.0", "[1.2.0, )": "1.2.0", "(1.2.0, 2.0)": "1.2.0", "[1.2.0]": "1.2.0", "(, 2.0]": None, "": None}
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(gate.minimum(text), expected)

    def test_baseline_version(self):
        published = ["0.1.0", "0.7.0", "0.8.0", "0.10.0"]
        self.assertEqual(gate.baseline_version(published, "0.9.0"), "0.8.0")
        self.assertEqual(gate.baseline_version(published, "0.8.0"), "0.8.0")
        self.assertIsNone(gate.baseline_version(published, "0.0.1"))
        self.assertIsNone(gate.baseline_version([], "1.0.0"))

    def test_baseline_of_a_release_is_never_a_preview(self):
        published = ["0.8.0", "0.9.0-preview.1", "0.9.0-preview.2"]
        self.assertEqual(gate.baseline_version(published, "0.9.0"), "0.8.0")
        self.assertEqual(gate.baseline_version([*published, "0.9.0"], "0.9.0"), "0.9.0")
        self.assertEqual(gate.baseline_version(published, "0.9.0-preview.1"), "0.9.0-preview.1")
        self.assertEqual(gate.baseline_version(published, "0.9.0-preview.3"), "0.9.0-preview.2")
        self.assertIsNone(gate.baseline_version(["0.9.0-preview.1"], "0.9.0"))


class NuspecTests(unittest.TestCase):
    def test_parse_groups_and_ungrouped_dependencies(self):
        xml = nuspec("Core", "1.0.0", {"": {"A": "1.0.0"}, "net10.0": {"B": "[2.0.0, )", "C": "(, 3.0]"}})
        xml = xml.replace("</group>", '<frameworkReference name="X" /></group>')
        parsed = gate.parse_nuspec(xml)
        self.assertEqual((parsed.id, parsed.version), ("Core", "1.0.0"))
        self.assertEqual(parsed.minimums, {("", "A"): "1.0.0", ("net10.0", "B"): "2.0.0", ("net10.0", "C"): None})

    def test_parse_without_namespace_or_dependencies(self):
        parsed = gate.parse_nuspec("<package><metadata><id>X</id><version>1.0.0</version></metadata></package>")
        self.assertEqual(parsed.minimums, {})

    def test_parse_rejects_a_nuspec_without_id(self):
        for xml in ("<package />", "<package><metadata><version>1.0.0</version></metadata></package>"):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                gate.parse_nuspec(xml)

    def test_read_packed(self):
        with tempfile.TemporaryDirectory() as folder:
            write_nupkg(folder, "Core.1.0.0.nupkg", nuspec("Core", "1.0.0", {}))
            write_nupkg(folder, "Broken.1.0.0.nupkg", None)
            self.assertEqual(gate.read_packed(os.path.join(folder, "Core.1.0.0.nupkg")).id, "Core")
            with self.assertRaisesRegex(ValueError, "expected one .nuspec at the root, found 0"):
                gate.read_packed(os.path.join(folder, "Broken.1.0.0.nupkg"))
            with zipfile.ZipFile(os.path.join(folder, "Core.1.0.0.nupkg"), "a") as archive:
                archive.writestr("Other.nuspec", nuspec("Other", "1.0.0", {}))
            with self.assertRaisesRegex(ValueError, "expected one .nuspec at the root, found 2"):
                gate.read_packed(os.path.join(folder, "Core.1.0.0.nupkg"))


class RaiseTests(unittest.TestCase):
    def test_raises_across_frameworks(self):
        packed = gate.parse_nuspec(adapter("0.9.0", "1.90.2"))
        baseline = gate.parse_nuspec(adapter("0.8.0", "1.85.0"))
        found = gate.raises(packed, baseline, {"LogAssertions"})
        self.assertEqual(
            found,
            [gate.Raise("TUnit.Assertions", "1.85.0", "1.90.2", ("net10.0", "net11.0")),
             gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ("net10.0", "net11.0"))],
        )

    def test_ignores_lowered_unchanged_new_and_skipped_dependencies(self):
        packed = gate.parse_nuspec(nuspec("X", "2.0.0", {"net10.0": {"A": "1.0.0", "B": "2.0.0", "Own": "2.0.0"},
                                                          "net11.0": {"C": "9.0.0"}}))
        baseline = gate.parse_nuspec(nuspec("X", "1.0.0", {"net10.0": {"A": "1.5.0", "B": "2.0.0", "Own": "1.0.0"}}))
        self.assertEqual(gate.raises(packed, baseline, {"Own"}), [])

    def test_ids_and_frameworks_match_without_regard_to_case(self):
        packed = gate.parse_nuspec(nuspec("X", "2.0.0", {"net10.0": {"TUnit.Core": "1.90.2", "LogAssertions": "2.0.0"}}))
        baseline = gate.parse_nuspec(nuspec("X", "1.0.0", {"NET10.0": {"tunit.core": "1.85.0", "logassertions": "1.0.0"}}))
        self.assertEqual(gate.raises(packed, baseline, {"LOGASSERTIONS"}), [gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ("net10.0",))])

    def test_a_minimum_where_there_was_none_is_a_raise(self):
        packed = gate.parse_nuspec(nuspec("X", "2.0.0", {"net10.0": {"A": "[1.5.0, 2.0]", "B": "1.0.0", "D": "(, 3.0]"}}))
        baseline = gate.parse_nuspec(nuspec("X", "1.0.0", {"net10.0": {"A": "(, 2.0]", "B": "", "D": "1.0.0"}}))
        self.assertEqual(
            gate.raises(packed, baseline, set()),
            [gate.Raise("A", None, "1.5.0", ("net10.0",)), gate.Raise("B", None, "1.0.0", ("net10.0",))],
        )

    def test_merge_keeps_no_minimum_as_the_lowest(self):
        none_before = gate.Raise("A", None, "2.0.0", ("net11.0",))
        versioned = gate.Raise("A", "1.0.0", "2.0.0", ("net10.0",))
        expected = [gate.Raise("A", None, "2.0.0", ("net10.0", "net11.0"))]
        self.assertEqual(gate.merge([versioned, none_before]), expected)
        self.assertEqual(gate.merge([none_before, versioned]), expected)

    def test_merge_and_lines_match_ids_without_regard_to_case(self):
        merged = gate.merge([gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ("net10.0",)),
                             gate.Raise("tunit.core", "1.80.0", "1.90.2", ("net11.0",))])
        self.assertEqual(merged, [gate.Raise("TUnit.Core", "1.80.0", "1.90.2", ("net10.0", "net11.0"))])
        lines = gate.suggested_lines([gate.Raise("A", "1.0.0", "2.0.0", ("net10.0",)), gate.Raise("a", "1.0.0", "3.0.0", ("net11.0",))])
        self.assertEqual(lines, ["- **`A`** minimum version raised from 1.0.0 to 2.0.0 on `net10.0`.",
                                 "- **`a`** minimum version raised from 1.0.0 to 3.0.0 on `net11.0`."])

    def test_a_four_part_version_is_the_published_three_part_one(self):
        nuget = FakeNuGet({"x": ["0.9.0"]}, {("x", "0.9.0"): nuspec("X", "0.9.0", {"net10.0": {"A": "1.0.0"}})})
        packed = gate.parse_nuspec(nuspec("X", "0.9.0.0", {"net10.0": {"A": "2.0.0"}}))
        comparison = gate.compare(packed, set(), nuget.fetch, nuget.fetch_text, "https://flat.test")
        self.assertEqual((comparison.baseline, comparison.published), ("0.9.0", True))

    def test_suggested_lines_for_a_minimum_where_there_was_none(self):
        items = [
            gate.Raise("A", None, "1.5.0", ()),
            gate.Raise("B", None, "2.0.0", ("net10.0",)),
            gate.Raise("B", "2.0.0", "2.1.0", ("net11.0",)),
        ]
        self.assertEqual(
            gate.suggested_lines(items),
            [
                "- **`A`** minimum version set to 1.5.0 (no minimum before).",
                "- **`B`** minimum version set to 2.0.0 on `net10.0` (no minimum before).",
                "- **`B`** minimum version raised from 2.0.0 to 2.1.0 on `net11.0`.",
            ],
        )

    def test_suggested_lines(self):
        items = [
            gate.Raise("TUnit.Assertions", "1.85.0", "1.90.2", ("net10.0", "net11.0")),
            gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ("net10.0", "net11.0")),
            gate.Raise("Grpc.Core.Api", "2.80.0", "2.85.0", ("net10.0",)),
            gate.Raise("M.E.Testing", "10.11.0", "10.11.1", ("net10.0",)),
            gate.Raise("M.E.Testing", "11.0.0", "11.0.1", ("net11.0",)),
        ]
        self.assertEqual(
            gate.suggested_lines(items),
            [
                TUNIT_LINE,
                "- **`Grpc.Core.Api`** minimum version raised from 2.80.0 to 2.85.0.",
                "- **`M.E.Testing`** minimum version raised from 10.11.0 to 10.11.1 on `net10.0`.",
                "- **`M.E.Testing`** minimum version raised from 11.0.0 to 11.0.1 on `net11.0`.",
            ],
        )

    def test_mentioned(self):
        item = gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ())
        self.assertTrue(gate.mentioned(TUNIT_LINE, item))
        self.assertTrue(gate.mentioned("- `TUnit.Core` now needs 1.90.2, see above", item))
        self.assertTrue(gate.mentioned("- `tunit.core` raised to 1.90.2.", item))
        self.assertTrue(gate.mentioned("- `TUnit.Core` raised to 2.0.0-RC.1.", gate.Raise("TUnit.Core", None, "2.0.0-rc.1", ())))
        for section in ("- `TUnit.Core` raised to 1.90.20.", "- `TUnit.Core` raised to 1.90.2-rc.1.",
                        "- `TUnit.Core` raised to 11.90.2.", "- `TUnit.Core` raised.\n- Needs 1.90.2.",
                        "- TUnit.Core raised to 1.90.2.", "- `TUnit.Core` raised to 1.90.2_1.", "- `TUnit.Core` raised to 1.90.2._x.",
                        "- `TUnit.Core` raised to x_1.90.2."):
            with self.subTest(section=section):
                self.assertFalse(gate.mentioned(section, item))

    def test_mentioned_reads_a_wrapped_list_item_as_one_entry(self):
        item = gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ())
        wrapped = "### Changed\n\n- **`TUnit.Assertions`** and **`TUnit.Core`** minimum versions raised from 1.85.0\n  to 1.90.2.\n"
        self.assertTrue(gate.mentioned(wrapped, item))
        for section in ("- **`TUnit.Core`** raised for\n  #7853 to 1.90.2.", "- **`TUnit.Core`** raised in December\n  2026. Now 1.90.2.",
                        "1. **`TUnit.Core`** raised in December\n   2026. Now 1.90.2."):
            with self.subTest(section=section):
                self.assertTrue(gate.mentioned(section, item))
        for section in ("- `TUnit.Core` raised.\n- 1.90.2 is new.", "### `TUnit.Core`\n1.90.2", "- `TUnit.Core` raised.\n\n1.90.2",
                        "- `TUnit.Core` raised.\n1. 1.90.2 is new.", "1. `TUnit.Core` raised.\n2. 1.90.2 is new.",
                        "- `TUnit.Core` raised.\n2. 1.90.2 is new."):
            with self.subTest(section=section):
                self.assertFalse(gate.mentioned(section, item))

    def test_a_setext_underline_a_thematic_break_or_code_ends_an_entry(self):
        item = gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ())
        self.assertTrue(gate.mentioned("`TUnit.Core` minimum\nraised to 1.90.2\n---\nOther text.", item))
        for section in ("`TUnit.Core` minimum updated\n----------------------------\nThe application version is 1.90.2.",
                        "`TUnit.Core` minimum updated\n===\nThe application version is 1.90.2.",
                        "- `TUnit.Core` raised.\n***\nThe application version is 1.90.2.",
                        "- `TUnit.Core` raised.\n```\n1.90.2\n```", "`TUnit.Core` raised.\n\n    1.90.2"):
            with self.subTest(section=section):
                self.assertFalse(gate.mentioned(section, item))
        self.assertEqual(gate.entries("Title\n===\n- a\n  b\n<!-- c -->\n- d"), ["Title", "===", "- a b", "- d"])

    def test_a_block_quote_marker_is_not_part_of_an_entry(self):
        item = gate.Raise("A", "1.0.0", "2.0.0", ())
        self.assertTrue(gate.mentioned("> - `A` raised\n> to 2.0.0.", item))
        for section in ("> [!NOTE]\n> **`A`** minimum version raised from\n> 2.0.0 to 3.0.0.", "> - `A` raised from\n> 2.0.0 to 3.0.0."):
            with self.subTest(section=section):
                self.assertFalse(gate.mentioned(section, item))
        self.assertEqual(gate.entries("> > - a\n> > b"), ["- a b"])

    def test_each_row_of_a_table_is_an_entry(self):
        item = gate.Raise("A", "1.0.0", "2.0.0", ())
        table = "Raised:\n| Dependency | Minimum |\n| --- | :-: |\n| `A` | {a} |\n| `B` | 2.0.0 |"
        self.assertFalse(gate.mentioned(table.format(a="1.0.0"), item))
        self.assertTrue(gate.mentioned(table.format(a="2.0.0"), item))
        self.assertEqual(gate.entries("| a |\n|-|\n| `A` |\nText\n- b\n  c"), ["| a |", "| `A` |", "Text", "- b c"])
        self.assertEqual(gate.entries("Not a table:\n| a\n- b"), ["Not a table: | a", "- b"])
        # A delimiter row with another number of cells than the row above it makes no table, so the paragraph goes on.
        self.assertTrue(gate.mentioned("- `A` | raised to\n  |---|\n  2.0.0.", item))
        self.assertEqual(gate.entries("a \\| b | c\n|-|-|\n| x |\n|-|"), ["a \\| b | c", "| x |", "|-|"])
        self.assertEqual(gate.entries("a \\| b\n|-|-|"), ["a \\| b |-|-|"])
        in_item = "- | Dependency | Minimum |\n  | --- | --- |\n  | `A` | {a} |\n  | `B` | 2.0.0 |"
        self.assertFalse(gate.mentioned(in_item.format(a="1.0.0"), item))
        self.assertTrue(gate.mentioned(in_item.format(a="2.0.0"), item))
        self.assertEqual(gate.entries("1. - | a |\n     |-|\n     | b |"), ["1. - | a |", "| b |"])
        # "2." cannot start a list inside a paragraph, so under one it is header text, not a list marker.
        under_paragraph = "Updated dependencies:\n2. | Dependency | Minimum |\n---|---|---\n| | `A` | {a} |\n| | `B` | 2.0.0 |"
        self.assertFalse(gate.mentioned(under_paragraph.format(a="1.0.0"), item))
        self.assertTrue(gate.mentioned(under_paragraph.format(a="2.0.0"), item))
        self.assertEqual(gate.entries(under_paragraph.format(a="1.0.0")),
                         ["Updated dependencies:", "2. | Dependency | Minimum |", "| | `A` | 1.0.0 |", "| | `B` | 2.0.0 |"])

    def test_html_comments_are_left_out_of_an_entry(self):
        item = gate.Raise("A", "1.0.0", "2.0.0", ())
        self.assertTrue(gate.mentioned("- `A` raised <!-- note\n  --> to 2.0.0.", item))
        self.assertTrue(gate.mentioned("Text <!--\n- `A` raised to 2.0.0.\n-->", item))
        self.assertEqual(gate.entries("<!-- a -->\n\n- b <!-- c -->"), ["- b "])

    def test_mentioned_reads_a_zero_fourth_part_as_the_same_version(self):
        for new, text in (("1.90.2.0", "1.90.2"), ("1.90.2", "1.90.2.0"), ("2.0.0.0-rc", "2.0.0-RC"), ("1.90", "1.90.0")):
            with self.subTest(new=new, text=text):
                self.assertTrue(gate.mentioned(f"- `A` raised to {text}.", gate.Raise("A", "1.0", new, ())))
        for new, text in (("1.90.2.1", "1.90.2"), ("1.90.2", "1.90.2.1"), ("10.0.0", ".NET 10.0"), ("1.90.2.0", "1.90.2.0.0")):
            with self.subTest(new=new, text=text):
                self.assertFalse(gate.mentioned(f"- `A` raised to {text}.", gate.Raise("A", "1.0", new, ())))

    def test_merge_reads_a_zero_fourth_part_as_the_same_minimum(self):
        merged = gate.merge([gate.Raise("A", "1.0.0", "1.90.2", ("net10.0",)), gate.Raise("A", "1.0.0", "1.90.2.0", ("net11.0",))])
        self.assertEqual(merged, [gate.Raise("A", "1.0.0", "1.90.2", ("net10.0", "net11.0"))])

    def test_mentioned_needs_the_new_minimum_not_the_old_one_or_a_comment(self):
        item = gate.Raise("A", "1.0.0", "2.0.0", ())
        self.assertTrue(gate.mentioned("- `A` raised from 1.0.0 to 2.0.0.", item))
        self.assertTrue(gate.mentioned("- `A` raised from 2.0.0 to 3.0.0 and later to 2.0.0 again.", item))
        for section in ("- `A` raised to _2.0.0_.", "- `A` raised to __2.0.0__.", "- `A` raised to [2.0.0](https://x.test)."):
            with self.subTest(section=section):
                self.assertTrue(gate.mentioned(section, item))
        for section in ("- `A` raised from 2.0.0 to 3.0.0.", "- `A` raised from `2.0.0` to `3.0.0`.", "- `A` raised from **2.0.0** to 3.0.0.",
                        "- `A` raised **from** 2.0.0 to 3.0.0.", "- `A` raised **from**\n  2.0.0 to 3.0.0.", "- `A` raised _from_ `2.0.0`.",
                        "- `A` raised from [2.0.0](https://x.test) to 3.0.0.",
                        "<!-- `A` 2.0.0 -->", "- `A` raised <!-- 2.0.0 -->."):
            with self.subTest(section=section):
                self.assertFalse(gate.mentioned(section, item))

    def test_mentioned_prerelease(self):
        item = gate.Raise("A", "1.0.0", "2.0.0-rc", ())
        for section in ("- `A` raised to 2.0.0-rc.", "- `A` raised to 2.0.0-rc, see above", "- `A` (2.0.0-rc)"):
            with self.subTest(section=section):
                self.assertTrue(gate.mentioned(section, item))
        for section in ("- `A` raised to 2.0.0-rc.preview.", "- `A` raised to 2.0.0-rc.1.", "- `A` raised to 2.0.0-rc-2."):
            with self.subTest(section=section):
                self.assertFalse(gate.mentioned(section, item))


class ReportTests(unittest.TestCase):
    TUNIT = (gate.Raise("TUnit.Assertions", "1.85.0", "1.90.2", ("net10.0",)),
             gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ("net10.0",)))

    def run_report(self, comparisons, changelog, release=False):
        out = io.StringIO()
        with redirect_stdout(out):
            passed = gate.report(comparisons, "0.9.0", changelog, release)
        return passed, out.getvalue()

    def adapter_comparison(self, published=False):
        return gate.Comparison("LogAssertions.TUnit", "0.8.0", published, self.TUNIT)

    def test_nothing_to_compare(self):
        comparisons = [gate.Comparison("LogAssertions", None, False, ()), gate.Comparison("LogAssertions.TUnit", "0.8.0", False, ())]
        passed, out = self.run_report(comparisons, "")
        self.assertTrue(passed)
        self.assertIn("LogAssertions 0.9.0: no earlier version on nuget.org", out)
        self.assertIn("LogAssertions.TUnit 0.9.0: no dependency minimum raised since 0.8.0", out)

    def test_release_pull_request_without_the_line_fails(self):
        passed, out = self.run_report([self.adapter_comparison()], "## [0.9.0] - 2026-12-07\n\n- Other.\n")
        self.assertFalse(passed)
        self.assertIn("::error::Dependency minimums raised since 0.8.0 that the CHANGELOG section of 0.9.0 does not name. "
                      f"Add:%0A{TUNIT_LINE}", out)
        self.assertIn("TUnit.Core: minimum raised from 1.85.0 to 1.90.2 (net10.0; missing from the CHANGELOG)", out)

    def test_the_advice_is_escaped_for_the_workflow_command(self):
        comparison = gate.Comparison("X", "0.8.0", False, (gate.Raise("A%B", "1.0.0", "2.0.0", ()),))
        passed, out = self.run_report([comparison], "## [0.9.0] - 2026-12-07\n\n- Other.\n")
        self.assertFalse(passed)
        self.assertIn("does not name. Add:%0A- **`A%25B`** minimum version raised from 1.0.0 to 2.0.0.\n", out)
        _, out = self.run_report([comparison], "")
        self.assertIn("::notice::Dependency minimums raised since 0.8.0 that the [Unreleased] section of the CHANGELOG does not "
                      "name. Add:%0A- **`A%25B`**", out)

    def test_release_pull_request_with_an_empty_section_fails(self):
        passed, out = self.run_report([self.adapter_comparison()], "## [0.9.0] - 2026-12-07\n\n## [0.8.0] - 2026-11-01\n\n- Old.\n")
        self.assertFalse(passed)
        self.assertIn("::error::Dependency minimums raised since 0.8.0 that the CHANGELOG section of 0.9.0", out)

    def test_a_prerelease_heading_is_not_the_section_of_the_release(self):
        passed, out = self.run_report([self.adapter_comparison()], "## [0.9.0-rc.1] - 2026-12-01\n\n- Other.\n")
        self.assertTrue(passed)
        self.assertIn("::notice::", out)

    def test_release_pull_request_with_the_line_passes(self):
        passed, out = self.run_report([self.adapter_comparison()], f"## [0.9.0] - 2026-12-07\n\n### Changed\n\n{TUNIT_LINE}\n")
        self.assertTrue(passed)
        self.assertIn("(net10.0; named in the CHANGELOG)", out)
        self.assertNotIn("::", out)

    def test_other_pull_request_gets_a_notice(self):
        passed, out = self.run_report([self.adapter_comparison()], "## [Unreleased]\n")
        self.assertTrue(passed)
        self.assertIn("::notice::Dependency minimums raised since 0.8.0 that the [Unreleased] section of the CHANGELOG", out)

    def test_after_a_release_a_section_does_not_enforce(self):
        passed, out = self.run_report([self.adapter_comparison(published=True)], "## [0.9.0] - 2026-12-07\n\n- Other.\n")
        self.assertTrue(passed)
        self.assertIn("::notice::", out)

    def test_release_build_enforces_without_a_section(self):
        raised = (gate.Raise("Grpc.Core.Api", "2.80.0", "2.85.0", ()),)
        passed, out = self.run_report([gate.Comparison("GrpcAssertions", "0.8.0", False, raised)], "", release=True)
        self.assertFalse(passed)
        self.assertIn("(all frameworks; missing from the CHANGELOG)", out)
        self.assertIn("- **`Grpc.Core.Api`** minimum version raised from 2.80.0 to 2.85.0.", out)

    def test_release_dry_run_of_a_published_version_gets_a_notice(self):
        passed, out = self.run_report([self.adapter_comparison(published=True)], "## [0.9.0] - 2026-12-07\n", release=True)
        self.assertTrue(passed)
        self.assertIn("::notice::Dependency minimums raised since 0.8.0 that the [Unreleased] section of the CHANGELOG", out)

    def test_core_and_adapter_raises_merge_to_the_lowest_old_minimum(self):
        core = gate.Comparison("X", "0.8.0", False, (gate.Raise("A", "1.5.0", "2.0.0", ("net10.0",)),))
        adapter_raises = (gate.Raise("A", "1.0.0", "2.0.0", ("net10.0", "net11.0")),)
        other = gate.Comparison("X.Other", "0.8.0", False, (gate.Raise("A", "1.7.0", "2.0.0", ("net10.0",)),))
        passed, out = self.run_report([core, gate.Comparison("X.TUnit", "0.8.0", False, adapter_raises), other], "")
        self.assertTrue(passed)
        self.assertIn("A: minimum raised from 1.0.0 to 2.0.0 (net10.0, net11.0; missing from the CHANGELOG)", out)
        self.assertEqual(out.count("- **`A`** minimum version raised"), 1)

    def test_a_line_under_unreleased_answers_the_notice(self):
        changelog = f"## [Unreleased]\n\n{TUNIT_LINE}\n\n## [0.9.0] - 2026-12-07\n\n- Other.\n"
        passed, out = self.run_report([self.adapter_comparison(published=True)], changelog)
        self.assertTrue(passed)
        self.assertIn("TUnit.Core: minimum raised from 1.85.0 to 1.90.2 (net10.0; named under [Unreleased])", out)
        self.assertNotIn("::", out)

    def test_a_line_under_unreleased_does_not_answer_an_enforced_raise(self):
        changelog = f"## [Unreleased]\n\n{TUNIT_LINE}\n\n## [0.9.0] - 2026-12-07\n\n- Other.\n"
        passed, out = self.run_report([self.adapter_comparison()], changelog)
        self.assertFalse(passed)
        self.assertIn("::error::", out)

    def test_a_raise_named_for_one_framework_keeps_the_framework_in_the_other_line(self):
        raised = (gate.Raise("M.E.Testing", "10.11.0", "10.11.1", ("net10.0",)),
                  gate.Raise("M.E.Testing", "11.0.0", "11.0.1", ("net11.0",)))
        changelog = "## [0.9.0] - 2026-12-07\n\n- **`M.E.Testing`** minimum version raised from 10.11.0 to 10.11.1 on `net10.0`.\n"
        passed, out = self.run_report([gate.Comparison("X", "0.8.0", False, raised)], changelog)
        self.assertFalse(passed)
        self.assertIn("Add:%0A- **`M.E.Testing`** minimum version raised from 11.0.0 to 11.0.1 on `net11.0`.", out)

    def test_changelog_section(self):
        self.assertEqual(gate.changelog_section("## [0.9.0] - 2026-12-07\n\n- A.\n", "0.9.0"), "## [0.9.0] - 2026-12-07\n\n- A.\n")
        self.assertEqual(gate.changelog_section("## [0.9.0] - 2026-12-07\n[0.9.0]: https://example.test/0.9.0\n", "0.9.0"), "")
        self.assertIsNone(gate.changelog_section("## [0.9.0-rc.1] - 2026-12-01\n\n- A.\n", "0.9.0"))

    def test_partly_published_release_enforces_only_the_unpublished_package(self):
        testing = (gate.Raise("M.E.Testing", "10.11.0", "10.11.1", ("net10.0",)),)
        core = gate.Comparison("LogAssertions", "0.9.0", True, testing)
        changelog = f"## [0.9.0] - 2026-12-07\n\n{TUNIT_LINE}\n"
        passed, out = self.run_report([core, self.adapter_comparison()], changelog, release=True)
        self.assertTrue(passed)
        self.assertNotIn("::error::", out)
        self.assertIn("::notice::Dependency minimums raised since 0.9.0 that the [Unreleased] section of the CHANGELOG", out)

    def test_a_raise_in_a_published_and_an_unpublished_package_is_enforced(self):
        core = gate.Comparison("LogAssertions", "0.9.0", True, self.TUNIT)
        passed, out = self.run_report([core, self.adapter_comparison()], "## [0.9.0] - 2026-12-07\n\n- Other.\n", release=True)
        self.assertFalse(passed)
        self.assertIn("::error::Dependency minimums raised since 0.8.0 that the CHANGELOG section of 0.9.0", out)
        self.assertNotIn("::notice::", out)

    def test_an_error_takes_the_old_minimum_of_the_unpublished_package(self):
        core = gate.Comparison("LogAssertions", "0.9.0", True, (gate.Raise("TUnit.Core", "1.80.0", "1.90.2", ("net10.0",)),))
        adapter_raises = (gate.Raise("TUnit.Core", "1.85.0", "1.90.2", ("net10.0",)),)
        unpublished = gate.Comparison("LogAssertions.TUnit", "0.8.0", False, adapter_raises)
        passed, out = self.run_report([core, unpublished], "## [0.9.0] - 2026-12-07\n\n- Other.\n", release=True)
        self.assertFalse(passed)
        self.assertIn("TUnit.Core: minimum raised from 1.85.0 to 1.90.2 (net10.0; missing from the CHANGELOG)", out)
        self.assertIn("Add:%0A- **`TUnit.Core`** minimum version raised from 1.85.0 to 1.90.2.", out)
        self.assertNotIn("1.80.0", out)

    def test_a_minimum_where_there_was_none_is_reported(self):
        raised = (gate.Raise("A", None, "1.5.0", ("net10.0",)),)
        passed, out = self.run_report([gate.Comparison("X", "0.8.0", False, raised)], "## [0.9.0] - 2026-12-07\n\n- Other.\n")
        self.assertFalse(passed)
        self.assertIn("A: minimum set to 1.5.0, none before (net10.0; missing from the CHANGELOG)", out)
        self.assertIn("- **`A`** minimum version set to 1.5.0 (no minimum before).", out)


class MainTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.artifacts = os.path.join(self.folder, "artifacts")
        os.makedirs(self.artifacts)
        write_nupkg(self.artifacts, "LogAssertions.0.9.0.nupkg", nuspec("LogAssertions", "0.9.0", {"net10.0": {"A": "1.0.0"}}))
        write_nupkg(self.artifacts, "LogAssertions.0.9.0.snupkg", None)
        write_nupkg(self.artifacts, "LogAssertions.TUnit.0.9.0.nupkg", adapter("0.9.0", "1.90.2"))
        self.changelog = os.path.join(self.folder, "CHANGELOG.md")
        self.write_changelog("## [0.9.0] - 2026-12-07\n\n- Other.\n")
        self.nuget = FakeNuGet(
            {"logassertions": ["0.8.0"], "logassertions.tunit": ["0.8.0"]},
            {("logassertions", "0.8.0"): nuspec("LogAssertions", "0.8.0", {"net10.0": {"A": "1.0.0"}}),
             ("logassertions.tunit", "0.8.0"): adapter("0.8.0", "1.85.0")},
        )

    def publish_preview(self) -> None:
        """Publishes 0.9.0-preview.1 of both packages, with the raised TUnit minimum of 0.9.0."""
        for package in ("logassertions", "logassertions.tunit"):
            self.nuget.versions[package].append("0.9.0-preview.1")
        self.nuget.nuspecs["logassertions", "0.9.0-preview.1"] = nuspec("LogAssertions", "0.9.0-preview.1", {"net10.0": {"A": "1.0.0"}})
        self.nuget.nuspecs["logassertions.tunit", "0.9.0-preview.1"] = adapter("0.9.0-preview.1", "1.90.2")

    def test_a_raise_that_a_preview_already_had_is_enforced_on_the_release(self):
        self.publish_preview()
        code, out = self.run_main({"RELEASE": "true"})
        self.assertEqual(code, 1)
        self.assertIn("Dependency minimums raised since 0.8.0 that the CHANGELOG section of 0.9.0", out)

    def test_a_next_preview_is_compared_with_the_preview_before_it(self):
        self.publish_preview()
        for name in os.listdir(self.artifacts):
            os.remove(os.path.join(self.artifacts, name))
        write_nupkg(self.artifacts, "LogAssertions.0.9.0-preview.2.nupkg", nuspec("LogAssertions", "0.9.0-preview.2", {"net10.0": {"A": "1.0.0"}}))
        write_nupkg(self.artifacts, "LogAssertions.TUnit.0.9.0-preview.2.nupkg", adapter("0.9.0-preview.2", "1.90.2"))
        self.write_changelog("## [0.9.0-preview.2] - 2026-12-07\n\n- Other.\n")
        code, _ = self.run_main({"RELEASE": "true"})
        self.assertEqual(code, 0)

    def write_changelog(self, text: str) -> None:
        with open(self.changelog, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_main(self, env, argv=None, fetch=None):
        out = io.StringIO()
        with redirect_stdout(out):
            code = gate.main(argv or ["x", self.artifacts, self.changelog], env, fetch or self.nuget.fetch, self.nuget.fetch_text)
        return code, out.getvalue()

    def test_usage(self):
        code, out = self.run_main({}, argv=["x"])
        self.assertEqual(code, 1)
        self.assertIn("usage:", out)

    def test_rejects_a_bad_release_flag(self):
        code, out = self.run_main({"RELEASE": "yes"})
        self.assertEqual(code, 1)
        self.assertIn("RELEASE must be 'true' or 'false'", out)

    def test_requires_packages(self):
        code, out = self.run_main({}, argv=["x", self.folder, self.changelog])
        self.assertEqual(code, 1)
        self.assertIn("must hold the packed .nupkg files", out)

    def test_a_dependency_between_packages_of_one_build_is_no_raise(self):
        """An adapter can depend on another adapter: xUnit.net has two packages."""
        for name, dependency in (("LogAssertions.Xunit", "LogAssertions"), ("LogAssertions.Xunit.Aot", "logassertions.xunit")):
            write_nupkg(self.artifacts, f"{name}.0.9.0.nupkg", nuspec(name, "0.9.0", {"net10.0": {dependency: "0.9.0"}}))
            self.nuget.versions[name.lower()] = ["0.8.0"]
            self.nuget.nuspecs[name.lower(), "0.8.0"] = nuspec(name, "0.8.0", {"net10.0": {dependency: "0.8.0"}})
        self.write_changelog(f"## [0.9.0] - 2026-12-07\n\n### Changed\n\n{TUNIT_LINE}\n")
        code, out = self.run_main({"RELEASE": "true"})
        self.assertEqual(code, 0, out)
        self.assertIn("LogAssertions.Xunit.Aot 0.9.0: no dependency minimum raised since 0.8.0", out)

    def test_release_pull_request_fails_without_the_line(self):
        code, out = self.run_main({})
        self.assertEqual(code, 1)
        self.assertIn("LogAssertions 0.9.0: no dependency minimum raised since 0.8.0", out)
        self.assertIn(f"Add:%0A{TUNIT_LINE}", out)
        self.assertNotIn("`LogAssertions`", out)

    def test_release_build_passes_with_the_line_and_reads_the_given_flat_container(self):
        self.write_changelog(f"## [0.9.0] - 2026-12-07\n\n### Changed\n\n{TUNIT_LINE}\n")
        code, _ = self.run_main({"RELEASE": "true", "FLAT_CONTAINER": "https://mirror.test/flat"})
        self.assertEqual(code, 0)
        self.assertTrue(self.nuget.urls)
        self.assertTrue(all(url.startswith("https://mirror.test/flat/") for url in self.nuget.urls), self.nuget.urls)

    def test_nuget_org_is_the_default_flat_container(self):
        for env in ({}, {"FLAT_CONTAINER": "  "}):
            with self.subTest(env=env):
                self.nuget.urls.clear()
                self.run_main(env)
                self.assertTrue(self.nuget.urls)
                self.assertTrue(all(url.startswith(gate.DEFAULT_FLAT_CONTAINER) for url in self.nuget.urls), self.nuget.urls)

    def test_an_unreadable_changelog_or_package_is_an_error(self):
        missing = os.path.join(self.folder, "missing.md")
        code, out = self.run_main({}, argv=["x", self.artifacts, missing])
        self.assertEqual(code, 1)
        self.assertIn("::error::Could not read the CHANGELOG or a packed package", out)
        with open(self.changelog, "wb") as handle:
            handle.write(b"## [0.9.0] \xff\n")
        code, out = self.run_main({})
        self.assertEqual(code, 1)
        self.assertIn("::error::Could not read the CHANGELOG or a packed package", out)
        self.write_changelog("## [0.9.0] - 2026-12-07\n\n- Other.\n")
        with open(os.path.join(self.artifacts, "Broken.0.9.0.nupkg"), "wb") as handle:
            handle.write(b"not a zip")
        code, out = self.run_main({})
        self.assertEqual(code, 1)
        self.assertIn("::error::Could not read the CHANGELOG or a packed package: File is not a zip file", out)

    def test_a_broken_archive_stream_is_an_error(self):
        for error in (zlib.error("Error -3 while decompressing data"), lzma.LZMAError("Corrupt input data"), EOFError("compressed file ended"),
                      RuntimeError("encrypted")):
            with self.subTest(error=error), mock.patch.object(gate, "read_packed", side_effect=error):
                code, out = self.run_main({})
                self.assertEqual(code, 1)
                self.assertIn(f"::error::Could not read the CHANGELOG or a packed package: {error}", out)

    def test_the_same_version_in_three_and_four_parts_is_one_version(self):
        write_nupkg(self.artifacts, "LogAssertions.TUnit.0.9.0.nupkg", adapter("0.9.0.0", "1.90.2"))
        code, out = self.run_main({})
        self.assertEqual(code, 1)
        self.assertNotIn("differ in version", out)
        self.assertIn("the CHANGELOG section of 0.9.0 does not name", out)

    def test_the_section_is_found_by_an_equal_version(self):
        write_nupkg(self.artifacts, "LogAssertions.0.9.0.nupkg", nuspec("LogAssertions", "0.9.0.0", {"net10.0": {"A": "1.0.0"}}))
        for heading in ("0.9.0", "0.9.0.0", "0.9", " 0.9.0 "):
            with self.subTest(heading=heading):
                self.write_changelog(f"## [Unreleased]\n\n## [{heading}] - 2026-12-07\n\n- Other.\n")
                code, out = self.run_main({})
                self.assertEqual(code, 1)
                self.assertIn(f"::error::Dependency minimums raised since 0.8.0 that the CHANGELOG section of {heading} does not name", out)
        for changelog in ("## [Unreleased]\n\n## [0.8.0] - 2026-11-01\n\n- Old.\n", "## [0.9.0\n] - 2026-12-07\n\n- Other.\n"):
            with self.subTest(changelog=changelog):
                self.write_changelog(changelog)
                code, out = self.run_main({})
                self.assertEqual(code, 0)
                self.assertIn("LogAssertions 0.9.0.0: no dependency minimum raised since 0.8.0", out)
                self.assertIn("::notice::", out)

    def test_a_packed_version_or_minimum_that_is_not_a_version_is_an_error(self):
        for version, dependency, bad in (("0.9.0", "$(AVersion)", "$(AVersion)"), ("$(Version)", "1.0.0", "$(Version)"),
                                         ("0.9.0", "1.0.0-$(Suffix)", "1.0.0-$(Suffix)"), ("0.9.0", "1.0.0.0.0", "1.0.0.0.0")):
            with self.subTest(version=version, dependency=dependency):
                write_nupkg(self.artifacts, "LogAssertions.0.9.0.nupkg", nuspec("LogAssertions", version, {"net10.0": {"A": dependency, "B": "(, 2.0]"}}))
                code, out = self.run_main({})
                self.assertEqual(code, 1)
                self.assertIn(f"::error::Could not read the CHANGELOG or a packed package: {os.path.join(self.artifacts, 'LogAssertions.0.9.0.nupkg')}: "
                              f"'{bad}' is not a version", out)

    def test_packages_that_differ_in_version_are_an_error(self):
        write_nupkg(self.artifacts, "LogAssertions.TUnit.0.9.0.nupkg", adapter("0.9.1", "1.90.2"))
        code, out = self.run_main({})
        self.assertEqual(code, 1)
        self.assertIn("::error::The packed packages differ in version (0.9.0, 0.9.1)", out)

    def test_build_metadata_does_not_hide_the_section(self):
        write_nupkg(self.artifacts, "LogAssertions.0.9.0.nupkg", nuspec("LogAssertions", "0.9.0+abc", {"net10.0": {"A": "1.0.0"}}))
        write_nupkg(self.artifacts, "LogAssertions.TUnit.0.9.0.nupkg", adapter("0.9.0+abc", "1.90.2"))
        code, out = self.run_main({})
        self.assertEqual(code, 1)
        self.assertIn("::error::Dependency minimums raised since 0.8.0 that the CHANGELOG section of 0.9.0 does not name", out)

    def test_an_error_text_is_escaped_for_the_workflow_command(self):
        def broken(url):
            raise OSError("50%\r\nhalf")

        _, out = self.run_main({}, fetch=broken)
        self.assertIn("::warning::Could not compare the dependency minimums: 50%25%0D%0Ahalf\n", out)

    def test_first_release_has_nothing_to_compare(self):
        self.nuget.versions = {}
        code, out = self.run_main({"RELEASE": "true"})
        self.assertEqual(code, 0)
        self.assertIn("LogAssertions.TUnit 0.9.0: no earlier version on nuget.org, nothing to compare", out)

    def test_unreadable_nuget_is_a_warning_except_on_a_release(self):
        def broken(url):
            raise OSError("no route to host")

        code, out = self.run_main({}, fetch=broken)
        self.assertEqual(code, 0)
        self.assertIn("::warning::Could not compare the dependency minimums: no route to host", out)
        code, out = self.run_main({"RELEASE": "true"}, fetch=broken)
        self.assertEqual(code, 1)
        self.assertIn("::error::Could not compare", out)

    def test_a_broken_http_response_is_handled_like_a_network_error(self):
        def truncated(url):
            raise http.client.IncompleteRead(b"{")

        code, out = self.run_main({}, fetch=truncated)
        self.assertEqual(code, 0)
        self.assertIn("::warning::Could not compare the dependency minimums: IncompleteRead", out)

    def test_a_broken_nuspec_or_json_is_handled_like_a_network_error(self):
        def bad_json(url):
            raise json.JSONDecodeError("Expecting value", "", 0)

        def bad_xml(url):
            return "<package"

        for fetch, fetch_text, text in ((bad_json, self.nuget.fetch_text, "Expecting value"), (self.nuget.fetch, bad_xml, "unclosed token")):
            with self.subTest(text=text):
                out = io.StringIO()
                with redirect_stdout(out):
                    code = gate.main(["x", self.artifacts, self.changelog], {}, fetch, fetch_text)
                self.assertEqual(code, 0)
                self.assertIn(f"::warning::Could not compare the dependency minimums: {text}", out.getvalue())

    def test_runs_as_a_script(self):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dependency_minimums.py")
        with mock.patch.object(sys, "argv", ["dependency_minimums.py"]), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                runpy.run_path(script, run_name="__main__")
        self.assertEqual(raised.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
