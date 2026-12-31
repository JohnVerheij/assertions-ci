#!/usr/bin/env python3
"""Tests for the family lint gate. Stdlib unittest only; run with: python -m unittest discover -s scripts -v"""
import contextlib
import io
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import family_lint as fl

# A minimal, fully-conforming changelog. Every invalid fixture below is a single
# mutation of this baseline, so a test failure points at exactly one rule.
VALID = """\
# Changelog

## [Unreleased]

## [1.1.0] - 2026-06-02: second release
### Added
- `Thing.New()` does a thing.
### Fixed
- `Thing.Old()` no longer misbehaves.

## [1.0.0] - 2026-06-01: first release
### Added
- `Thing.Old()` does a thing.

[unreleased]: https://example.com/compare/v1.1.0...HEAD
[1.1.0]: https://example.com/compare/v1.0.0...v1.1.0
[1.0.0]: https://example.com/releases/tag/v1.0.0
"""


def _matches(issues, needle):
    return any(needle in issue for issue in issues)


# The same changelog after two previews of 1.2.0, and after the release.
PREVIEWS = VALID.replace("## [1.1.0]", """## [1.2.0-preview.2] - 2026-06-04: second preview
### Added
- `Thing.Try()` tries a thing.

## [1.2.0-preview.1] - 2026-06-03: first preview
### Added
- `Thing.Attempt()` tries a thing.

## [1.1.0]""").replace("v1.1.0...HEAD\n", """v1.2.0-preview.2...HEAD
[1.2.0-preview.2]: https://example.com/compare/v1.2.0-preview.1...v1.2.0-preview.2
[1.2.0-preview.1]: https://example.com/compare/v1.1.0...v1.2.0-preview.1
""")
RELEASED = PREVIEWS.replace("## [1.2.0-preview.2]", """## [1.2.0] - 2026-06-05: third release
### Added
- `Thing.Try()` tries a thing.

## [1.2.0-preview.2]""").replace("v1.2.0-preview.2...HEAD\n", """v1.2.0...HEAD
[1.2.0]: https://example.com/compare/v1.1.0...v1.2.0
""")


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = self._td.name
        self.addCleanup(self._td.cleanup)

    def changelog(self, text):
        path = os.path.join(self.dir, "CHANGELOG.md")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return fl.lint_changelog(path)

    def csproj(self, name, tags):
        path = os.path.join(self.dir, name)
        body = tags if tags is None else f"<Project><PropertyGroup><PackageTags>{tags}</PackageTags></PropertyGroup></Project>"
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(body or "<Project></Project>")
        return fl.lint_tags(path)


class ChangelogTests(_Base):
    def test_valid_changelog_has_no_issues(self):
        self.assertEqual(self.changelog(VALID), [])

    def test_missing_unreleased_section_flagged(self):
        text = VALID.replace("## [Unreleased]\n\n", "")
        self.assertTrue(_matches(self.changelog(text), "missing '## [Unreleased]' section"))

    def test_missing_unreleased_footer_flagged(self):
        text = VALID.replace("[unreleased]: https://example.com/compare/v1.1.0...HEAD\n", "")
        self.assertTrue(_matches(self.changelog(text), "missing '[unreleased]:' footer link"))

    def test_first_section_must_be_unreleased(self):
        text = VALID.replace("## [Unreleased]\n\n", "")
        self.assertTrue(_matches(self.changelog(text), "first section must be '## [Unreleased]'"))

    def test_sub_header_deeper_than_h3_flagged(self):
        text = VALID.replace("### Added\n- `Thing.New()`", "### Added\n#### Nested\n- `Thing.New()`", 1)
        self.assertTrue(_matches(self.changelog(text), "sub-header deeper than '###'"))

    def test_non_standard_section_flagged(self):
        text = VALID.replace("### Added\n- `Thing.New()`", "### Notes\n- `Thing.New()`", 1)
        self.assertTrue(_matches(self.changelog(text), "non-standard section '### Notes'"))

    def test_out_of_order_sections_flagged(self):
        # Fixed (index 4) before Added (index 0) under the same version.
        text = VALID.replace(
            "### Added\n- `Thing.New()` does a thing.\n### Fixed\n- `Thing.Old()` no longer misbehaves.",
            "### Fixed\n- `Thing.Old()` no longer misbehaves.\n### Added\n- `Thing.New()` does a thing.",
        )
        self.assertTrue(_matches(self.changelog(text), "out of order"))

    def test_duplicate_section_flagged(self):
        # Two '### Added' blocks under one version (same rank) must be flagged.
        text = VALID.replace(
            "### Added\n- `Thing.New()` does a thing.\n### Fixed",
            "### Added\n- `Thing.New()` does a thing.\n### Added\n- `Thing.Extra()` also.\n### Fixed",
            1,
        )
        self.assertTrue(_matches(self.changelog(text), "duplicate '### Added'"))

    def test_duplicate_unreleased_flagged(self):
        text = VALID.replace("## [Unreleased]\n\n", "## [Unreleased]\n\n## [Unreleased]\n\n", 1)
        self.assertTrue(_matches(self.changelog(text), "duplicate '## [Unreleased]'"))

    def test_footer_missing_space_flagged(self):
        # '[1.0.0]:https://...' must get a targeted spacing error, not fall
        # through to a generic 'has no footer link'.
        text = VALID.replace(
            "[1.0.0]: https://example.com/releases/tag/v1.0.0",
            "[1.0.0]:https://example.com/releases/tag/v1.0.0",
        )
        issues = self.changelog(text)
        self.assertTrue(_matches(issues, "needs exactly one space after ':'"))
        self.assertFalse(_matches(issues, "has no footer link"))

    def test_unreleased_footer_missing_space_flagged(self):
        text = VALID.replace(
            "[unreleased]: https://example.com/compare/v1.1.0...HEAD",
            "[unreleased]:https://example.com/compare/v1.1.0...HEAD",
        )
        self.assertTrue(_matches(self.changelog(text), "needs exactly one space after ':'"))

    def test_version_header_without_summary_flagged(self):
        text = VALID.replace("## [1.0.0] - 2026-06-01: first release", "## [1.0.0] - 2026-06-01")
        self.assertTrue(_matches(self.changelog(text), "version header not"))

    def test_malformed_version_header_flagged(self):
        # A '## [' header that is neither '## [Unreleased]' nor a valid 'x.y.z'
        # must be flagged, not silently skipped.
        for bad in ("## [1.0]", "## [v1.0.0]", "## [abc]"):
            with self.subTest(header=bad):
                text = VALID.replace("## [1.0.0] - 2026-06-01: first release", f"{bad} - 2026-06-01: first release")
                self.assertTrue(_matches(self.changelog(text), "malformed version header"))

    def test_previews_are_valid_versions(self):
        self.assertEqual(self.changelog(PREVIEWS), [])
        self.assertEqual(self.changelog(RELEASED), [])

    def test_other_suffixes_flagged(self):
        for bad in ("1.2.0-preview", "1.2.0-preview.0", "1.2.0-preview.01", "1.2.0-preview1", "1.2.0-beta.1", "1.2.0-rc.1"):
            with self.subTest(version=bad):
                self.assertTrue(_matches(self.changelog(PREVIEWS.replace("1.2.0-preview.2", bad)), "malformed version header"))

    def test_preview_above_its_release_flagged(self):
        text = RELEASED.replace("[1.2.0] - 2026-06-05", "[X] - 2026-06-05").replace("[1.2.0-preview.2] - 2026-06-04", "[1.2.0] - 2026-06-04")
        text = text.replace("[X] - 2026-06-05", "[1.2.0-preview.2] - 2026-06-05")
        self.assertTrue(_matches(self.changelog(text), "[1.2.0-preview.2] should sit above [1.2.0], not below"))

    def test_previews_are_ordered_by_number(self):
        self.assertEqual(sorted(["1.2.0", "1.2.0-preview.10", "1.1.9", "1.2.0-preview.9", "1.2.1-preview.1"], key=fl._ver),
                         ["1.1.9", "1.2.0-preview.9", "1.2.0-preview.10", "1.2.0", "1.2.1-preview.1"])

    def test_preview_without_footer_flagged(self):
        text = PREVIEWS.replace("[1.2.0-preview.1]: https://example.com/compare/v1.1.0...v1.2.0-preview.1\n", "")
        self.assertTrue(_matches(self.changelog(text), "[1.2.0-preview.1] version section has no footer link"))

    def test_ascending_version_order_flagged(self):
        text = VALID.replace(
            "## [1.1.0] - 2026-06-02: second release", "## [0.9.0] - 2026-06-02: second release"
        ).replace("[1.1.0]: https://example.com/compare/v1.0.0...v1.1.0",
                  "[0.9.0]: https://example.com/compare/v1.0.0...v0.9.0")
        self.assertTrue(_matches(self.changelog(text), "newest-first"))

    def test_footer_wrong_target_flagged(self):
        text = VALID.replace(
            "[1.0.0]: https://example.com/releases/tag/v1.0.0",
            "[1.0.0]: https://example.com/releases/tag/v9.9.9",
        )
        self.assertTrue(_matches(self.changelog(text), "should target 'v1.0.0'"))

    def test_unreleased_footer_wrong_target_flagged(self):
        text = VALID.replace(
            "[unreleased]: https://example.com/compare/v1.1.0...HEAD",
            "[unreleased]: https://example.com/compare/v1.1.0...main",
        )
        self.assertTrue(_matches(self.changelog(text), "should target 'HEAD'"))

    def test_unreleased_footer_that_misses_the_newest_version_flagged(self):
        text = VALID.replace("compare/v1.1.0...HEAD", "compare/v1.0.0...HEAD")
        self.assertEqual(self.changelog(text), ["L15: footer [unreleased] should compare from the newest version, "
                                                "'v1.1.0...HEAD': 'https://example.com/compare/v1.0.0...HEAD'"])

    def test_unreleased_footer_of_a_longer_version_flagged(self):
        text = VALID.replace("compare/v1.1.0...HEAD", "compare/v11.1.0...HEAD")
        self.assertTrue(_matches(self.changelog(text), "should compare from the newest version, 'v1.1.0...HEAD'"))

    def test_unreleased_footer_after_a_release_of_previews_flagged(self):
        text = RELEASED.replace("compare/v1.2.0...HEAD", "compare/v1.2.0-preview.2...HEAD")
        self.assertTrue(_matches(self.changelog(text), "should compare from the newest version, 'v1.2.0...HEAD'"))

    def test_unreleased_footer_before_the_first_version_is_fine(self):
        text = "# Changelog\n\n## [Unreleased]\n\n[unreleased]: https://example.com/commits/HEAD\n"
        self.assertEqual(self.changelog(text), [])

    def test_version_section_without_footer_flagged(self):
        text = VALID.replace("[1.0.0]: https://example.com/releases/tag/v1.0.0\n", "")
        self.assertTrue(_matches(self.changelog(text), "[1.0.0] version section has no footer link"))

    def test_footer_without_version_section_flagged(self):
        text = VALID.replace(
            "[1.0.0]: https://example.com/releases/tag/v1.0.0",
            "[1.0.0]: https://example.com/releases/tag/v1.0.0\n[0.5.0]: https://example.com/releases/tag/v0.5.0",
        )
        self.assertTrue(_matches(self.changelog(text), "[0.5.0] footer link has no version section"))


class TagTests(_Base):
    ADAPTER = "Foo.TUnit.csproj"
    CORE = "Foo.csproj"

    def test_valid_adapter_tags(self):
        self.assertEqual(self.csproj(self.ADAPTER, "tunit;assertions;testing;logging;dotnet;aot"), [])

    def test_tags_in_a_comment_do_not_count(self):
        path = os.path.join(self.dir, self.CORE)
        _write(self.dir, self.CORE, "<Project><PropertyGroup>\n<!-- <PackageTags>tunit</PackageTags> -->\n"
               "<PackageTags>assertions;testing;dotnet;aot</PackageTags>\n</PropertyGroup></Project>")
        self.assertEqual(fl.lint_tags(path), [])

    def test_adapters_of_other_test_frameworks(self):
        for name, tag in (("MSTest", "mstest"), ("NUnit", "nunit"), ("Xunit", "xunit"), ("Xunit.Aot", "xunit")):
            with self.subTest(name):
                self.assertEqual(self.csproj(f"Foo.{name}.csproj", f"{tag};assertions;testing;dotnet;aot"), [])
                self.assertTrue(_matches(self.csproj(f"Foo.{name}.csproj", "assertions;testing;dotnet;aot"),
                                         f"must start with '{tag};assertions;testing'"))

    def test_a_core_can_name_other_test_frameworks(self):
        self.assertEqual(self.csproj(self.CORE, "assertions;testing;mstest;nunit;xunit;dotnet;aot"), [])

    def test_valid_core_tags(self):
        self.assertEqual(self.csproj(self.CORE, "assertions;testing;logging;dotnet;aot"), [])

    def test_adapter_wrong_lead_flagged(self):
        issues = self.csproj(self.ADAPTER, "assertions;tunit;testing;dotnet;aot")
        self.assertTrue(_matches(issues, "must start with 'tunit;assertions;testing'"))

    def test_core_wrong_lead_flagged(self):
        issues = self.csproj(self.CORE, "testing;assertions;logging;dotnet;aot")
        self.assertTrue(_matches(issues, "must start with 'assertions;testing'"))

    def test_core_containing_tunit_flagged(self):
        issues = self.csproj(self.CORE, "assertions;testing;tunit;dotnet;aot")
        self.assertTrue(_matches(issues, "must not contain 'tunit'"))

    def test_wrong_trailer_flagged(self):
        issues = self.csproj(self.CORE, "assertions;testing;logging;aot;dotnet")
        self.assertTrue(_matches(issues, "must end with 'dotnet;aot'"))

    def test_csproj_without_tags_is_ignored(self):
        self.assertEqual(self.csproj(self.CORE, None), [])



def _write(root, name, text):
    path = os.path.join(root, *name.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return name


class VersionTests(_Base):
    def repo(self, *versions, changelog=VALID):
        for number, version in enumerate(versions):
            body = "" if version is None else f"<Version>{version}</Version>"
            _write(self.dir, f"src/P{number}/P{number}.csproj", f"<Project><PropertyGroup>{body}</PropertyGroup></Project>")
        if changelog is not None:
            _write(self.dir, "CHANGELOG.md", changelog)
        return fl.lint_versions(self.dir)

    def test_the_same_version_everywhere_is_fine(self):
        self.assertEqual(self.repo("1.1.0", "1.1.0", "1.1.0"), [])

    def test_a_project_left_at_the_last_version_flagged(self):
        self.assertEqual(self.repo("1.1.0", "1.0.0", "1.1.0"),
                         ["src: the projects differ in <Version>: 1.1.0 in P0.csproj, P2.csproj; 1.0.0 in P1.csproj"])

    def test_a_project_without_a_version_flagged(self):
        self.assertEqual(self.repo("1.1.0", None), ["src: the projects differ in <Version>: 1.1.0 in P0.csproj; none in P1.csproj"])

    def test_an_empty_version_flagged(self):
        self.assertEqual(self.repo("1.1.0", ""), ["src: the projects differ in <Version>: 1.1.0 in P0.csproj; empty in P1.csproj"])
        project = "<Project><PropertyGroup><Version>1.1.0</Version><Version/></PropertyGroup></Project>"
        _write(self.dir, "src/P1/P1.csproj", project)
        self.assertEqual(self.repo("1.1.0"), ["src: P1.csproj has more than one <Version>: 1.1.0, empty"])

    def test_a_project_with_two_versions_flagged(self):
        project = "<Project><PropertyGroup><Version>1.1.0</Version><Version>1.0.0</Version></PropertyGroup></Project>"
        for name in ("P1", "P2"):
            _write(self.dir, f"src/{name}/{name}.csproj", project)
        self.assertEqual(self.repo("1.1.0"), ["src: P1.csproj has more than one <Version>: 1.1.0, 1.0.0",
                                              "src: P2.csproj has more than one <Version>: 1.1.0, 1.0.0"])

    def test_a_version_in_a_comment_does_not_count(self):
        _write(self.dir, "src/P2/P2.csproj", "<Project><!-- <Version>1.0.0</Version> --><PropertyGroup><Version> 1.1.0 </Version></PropertyGroup></Project>")
        self.assertEqual(self.repo("1.1.0", "1.1.0"), [])

    def test_every_way_to_write_the_property_counts(self):
        for number, project in enumerate((
            '<Project><PropertyGroup><Version >1.1.0</Version></PropertyGroup></Project>',
            '<Project><PropertyGroup><Version Condition="">1.1.0</Version></PropertyGroup></Project>',
            '<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003"><PropertyGroup><Version>1.1.0</Version></PropertyGroup></Project>',
        ), start=5):
            _write(self.dir, f"src/P{number}/P{number}.csproj", project)
        self.assertEqual(self.repo("1.1.0"), [])

    def test_the_version_of_a_package_reference_does_not_count(self):
        _write(self.dir, "src/P1/P1.csproj", '<Project><ItemGroup><PackageReference Include="A"><Version>1.1.0</Version></PackageReference></ItemGroup></Project>')
        self.assertEqual(self.repo("1.1.0"), ["src: the projects differ in <Version>: 1.1.0 in P0.csproj; none in P1.csproj"])

    def test_a_project_that_is_not_xml_has_no_version(self):
        _write(self.dir, "src/P1/P1.csproj", "<Project><PropertyGroup><Version>1.1.0</Version>")
        self.assertEqual(self.repo("1.1.0"), ["src: the projects differ in <Version>: 1.1.0 in P0.csproj; none in P1.csproj"])

    def test_projects_behind_the_changelog_flagged(self):
        self.assertEqual(self.repo("1.0.0", "1.0.0"), ["src: <Version> is 1.0.0, and CHANGELOG.md has a section for 1.1.0"])

    def test_a_preview_behind_its_release_flagged(self):
        self.assertEqual(self.repo("1.2.0-preview.2", changelog=RELEASED),
                         ["src: <Version> is 1.2.0-preview.2, and CHANGELOG.md has a section for 1.2.0"])

    def test_projects_ahead_of_the_changelog_are_fine(self):
        self.assertEqual(self.repo("1.2.0", "1.2.0"), [])

    def test_without_a_changelog_only_the_projects_are_compared(self):
        self.assertEqual(self.repo("1.0.0", "1.0.0", changelog=None), [])

    def test_a_version_in_another_form_flagged(self):
        for version in ("$(FamilyVersion)", None, "1.2", "1.2.0-rc.1", "1.2.0-preview", "1.2.0-preview.0", "1.2.0.1"):
            with self.subTest(version=version):
                self.assertEqual(self.repo(version, version),
                                 [f"src: <Version> is {version or 'none'}, and a release needs one such as 1.2.0 or 1.2.0-preview.1"])

    def test_a_repository_without_projects_is_fine(self):
        self.assertEqual(self.repo(), [])


CI = """name: CI
jobs:
  other:
    runs-on: ubuntu-latest
    with:
      package: Unrelated
  ci:
    # The gates.
    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha} # v1.2.3
    with:
      package: GrpcAssertions
      expected-package-files: |
        build/A.targets
        buildTransitive/A.targets
      readme-samples: enforce

      test-macos-arm64: true   # own code for macOS
    permissions:
      contents: read
  last:
    runs-on: ubuntu-latest
"""
RELEASE = """name: Release
jobs:
  build:
    with:
      readme-samples: 'enforce'
      package: GrpcAssertions
      test-macos-arm64: true
      expected-package-files: |
        build/A.targets
        buildTransitive/A.targets
      release: true
    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha} # v1.2.3
"""


class WorkflowInputTests(_Base):
    def workflows(self, ci=CI, release=RELEASE):
        for name, text in (("ci.yml", ci), ("release.yml", release)):
            if text is not None:
                _write(self.dir, f".github/workflows/{name}", text)
        return fl.lint_workflows(self.dir)

    def test_the_same_inputs_are_fine_in_any_order_with_or_without_comments_and_quotes(self):
        self.assertEqual(self.workflows(), [])

    def test_a_system_that_only_ci_tests_flagged(self):
        self.assertEqual(self.workflows(release=RELEASE.replace("      test-macos-arm64: true\n", "")),
                         [".github/workflows/release.yml: input test-macos-arm64 of package-ci.yml is not set, in ci.yml it is true"])

    def test_an_input_that_only_the_release_has_flagged(self):
        self.assertEqual(self.workflows(ci=CI.replace("      readme-samples: enforce\n", "")),
                         [".github/workflows/release.yml: input readme-samples of package-ci.yml is enforce, in ci.yml it is not set"])

    def test_another_line_in_a_value_flagged(self):
        self.assertEqual(self.workflows(release=RELEASE.replace("        buildTransitive/A.targets\n", "")),
                         [".github/workflows/release.yml: input expected-package-files of package-ci.yml is | ['build/A.targets'], "
                          "in ci.yml it is | ['build/A.targets', 'buildTransitive/A.targets']"])

    def test_a_number_sign_in_a_block_value_is_part_of_it(self):
        for line in ("        # buildTransitive/A.targets\n", "        buildTransitive/A.targets # both\n"):
            with self.subTest(line=line):
                value = line.strip()
                self.assertEqual(self.workflows(release=RELEASE.replace("        buildTransitive/A.targets\n", line)),
                                 [f".github/workflows/release.yml: input expected-package-files of package-ci.yml is | ['build/A.targets', '{value}'], "
                                  "in ci.yml it is | ['build/A.targets', 'buildTransitive/A.targets']"])

    def test_a_comment_that_ends_a_block_value_is_no_part_of_it(self):
        for line in ("       # one space less than the value\n", "      # as deep as the inputs\n", "# at the start\n"):
            with self.subTest(line=line):
                self.assertEqual(self.workflows(release=RELEASE.replace("      release: true\n", line + "      release: true\n")), [])

    def test_a_comment_after_the_one_that_ends_a_block_value_is_no_part_of_it(self):
        comments = "      # not shipped yet:\n        # build/B.targets\n"
        self.assertEqual(self.workflows(release=RELEASE.replace("      release: true\n", comments + "      release: true\n")), [])

    def test_a_boolean_in_quotes_is_text(self):
        for value in ("'true'", '"true"', "'false'", '"false"', "'True'", '"FALSE"'):
            with self.subTest(value=value):
                plain = value[1:-1].lower()
                self.assertEqual(self.workflows(ci=CI.replace("arm64: true", f"arm64: {plain}"),
                                                release=RELEASE.replace("arm64: true", f"arm64: {value}")),
                                 [f".github/workflows/release.yml: input test-macos-arm64 of package-ci.yml is '{value[1:-1]}', in ci.yml it is {plain}"])

    def test_a_boolean_can_be_written_in_three_ways(self):
        for yes, no in (("true", "false"), ("True", "False"), ("TRUE", "FALSE")):
            with self.subTest(yes=yes):
                self.assertEqual(self.workflows(release=RELEASE.replace("arm64: true", f"arm64: {yes}")), [])
                self.assertEqual(self.workflows(release=RELEASE.replace("arm64: true", f"arm64: {no}")),
                                 [".github/workflows/release.yml: input test-macos-arm64 of package-ci.yml is false, in ci.yml it is true"])

    def test_the_indentation_of_a_block_value_does_not_count(self):
        ci = CI.replace("      readme-samples: enforce\n", "      license-allowlist: |\n        A=MIT\n        B=MIT\n        C=MIT\n      readme-samples: enforce\n")
        release = RELEASE.replace("        build", "          build").replace(
            "      release: true\n", "      license-allowlist: |\n       A=MIT\n         B=MIT\n       C=MIT\n      release: true\n")
        self.assertEqual(self.workflows(ci=ci, release=release), [])

    def test_two_paths_on_one_line_are_not_two_lines(self):
        release = RELEASE.replace("build/A.targets\n        build", "build/A.targets build")
        self.assertEqual(self.workflows(release=release),
                         [".github/workflows/release.yml: input expected-package-files of package-ci.yml is "
                          "| ['build/A.targets buildTransitive/A.targets'], in ci.yml it is | ['build/A.targets', 'buildTransitive/A.targets']"])

    def test_a_block_value_is_not_a_text_that_looks_like_one(self):
        ci, release = (text.replace("      package: ", "      license-allowlist: |\n        A=MIT\n      package: ") for text in (CI, RELEASE))
        for value, shown in (("'| A=MIT'", "| A=MIT"), ('"| [A=MIT]"', "| [A=MIT]"), ("|\n        A=MIT\n        | A=MIT", "| ['A=MIT', '| A=MIT']"),
                             ("|\n        A=MIT | A=MIT", "| ['A=MIT | A=MIT']"), ("|-\n        A=MIT", "|- ['A=MIT']")):
            with self.subTest(value=value):
                self.assertEqual(self.workflows(ci=ci, release=release.replace("|\n        A=MIT", value)),
                                 [f".github/workflows/release.yml: input license-allowlist of package-ci.yml is {shown}, in ci.yml it is | ['A=MIT']"])

    def test_a_call_without_inputs_has_none(self):
        call = "jobs:\n  build:\n    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}\n"
        self.assertEqual(self.workflows(ci=call, release=call), [])
        self.assertEqual(self.workflows(ci=call + "    with:\n", release=call), [])

    def test_the_inputs_of_another_job_do_not_count(self):
        call = "jobs:\n  build:\n    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}\n"
        other = "  other:\n    runs-on: ubuntu-latest\n    with:\n      package: Unrelated\n"
        self.assertEqual(self.workflows(ci=call + other, release=call), [])
        self.assertEqual(self.workflows(ci=call.replace("  build:\n", other + "  build:\n"), release=call), [])

    def test_comments_and_lists_in_the_job_are_fine(self):
        release = (RELEASE.replace("    with:\n", "    needs:\n    - gate\n# At the start of the line.\n    with:   # as in ci.yml\n# Another.\n")
                   .replace("      release: true\n", "      release: true   # the \"only\" difference\n    # uses: a/package-ci.yml@v1\n"))
        self.assertEqual(self.workflows(release=release), [])

    def test_a_comment_that_names_the_workflow_is_not_a_call(self):
        for text in (
            "# uses: a/package-ci.yml@v1\n",
            "    # As package-ci.yml, which has no such step.\n    runs-on: ubuntu-latest\n",
            "    steps:\n      - run: |\n          # uses: a/package-ci.yml@v1\n          echo\n",
        ):
            with self.subTest(text=text):
                other = "  other:\n" + text
                self.assertEqual(self.workflows(ci=CI + other, release=RELEASE.replace("jobs:\n", "jobs:\n" + other)), [])

    def test_another_line_that_names_the_workflow_flagged(self):
        for text in (
            "    uses: JohnVerheij/assertions-ci/.github/workflows/package-lint.yml@{sha} # as package-ci.yml\n",
            "    name: As a/package-ci.yml@v1\n",
            "    name: echo \"x # uses: a/package-ci.yml@v1 \"\n",
            "    name: the first line\n      a/package-ci.yml@v1\n",
            "    env: { CALL: a/package-ci.yml@v1 }\n",
            "    steps:\n      - run: echo uses a/package-ci.yml@v1\n",
            "    steps:\n      - run: |\n          cat package-ci.yml\n",
        ):
            with self.subTest(text=text):
                other = "  other:\n" + text
                for release in (RELEASE.replace("jobs:\n", "jobs:\n" + other), "jobs:\n" + other):
                    self.assertEqual(self.workflows(release=release), [f".github/workflows/release.yml: {fl.UNREADABLE_CALL}"])

    def test_an_expression_flagged_also_when_both_have_it(self):
        value = "${{ github.event_name == github.ref_name }}"
        error = ("input test-macos-arm64 of package-ci.yml is an expression, which can give a release another value than CI; "
                 "write the value itself")
        ci, release = (text.replace("arm64: true", f"arm64: {value}") for text in (CI, RELEASE))
        self.assertEqual(self.workflows(ci=ci, release=release),
                         [f".github/workflows/ci.yml: {error}", f".github/workflows/release.yml: {error}"])
        self.assertEqual(self.workflows(ci=ci), [f".github/workflows/ci.yml: {error}"])
        self.assertEqual(self.workflows(release=release), [f".github/workflows/release.yml: {error}"])

    def test_an_expression_in_a_block_value_flagged(self):
        self.assertEqual(self.workflows(release=RELEASE.replace("        build/A.targets\n", "        ${{ vars.FILES }}\n")),
                         [".github/workflows/release.yml: input expected-package-files of package-ci.yml is an expression, which "
                          "can give a release another value than CI; write the value itself"])

    def test_the_input_release_can_be_an_expression(self):
        self.assertEqual(self.workflows(release=RELEASE.replace("release: true", "release: ${{ github.ref_type == github.ref }}")), [])

    def test_an_empty_value_is_not_the_same_as_no_input(self):
        self.assertEqual(self.workflows(release=RELEASE.replace("'enforce'", "''")),
                         [".github/workflows/release.yml: input readme-samples of package-ci.yml is empty, in ci.yml it is enforce"])

    def test_a_block_value_without_lines_is_empty(self):
        ci = CI.replace("      readme-samples:", "      license-allowlist: |\n      readme-samples:")
        self.assertEqual(self.workflows(ci=ci, release=RELEASE.replace("      release: true\n", "      license-allowlist: ''\n      release: true\n")), [])

    def test_a_call_in_another_form_flagged(self):
        start, end = RELEASE.index("    with:"), RELEASE.index("    uses:")
        quoted = RELEASE.replace("uses: JohnVerheij", 'uses: "JohnVerheij').replace("@{sha}", '@{sha}"')
        for release in (
            quoted,
            RELEASE.replace("    uses:", '    "uses":'),
            RELEASE.replace("uses: JohnVerheij/", "uses: JohnVerheij#/"),
            RELEASE.replace("uses: JohnVerheij/", "uses : JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "? uses\n    : JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "!!str uses: JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "&key uses: JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", '"\\u0075ses": JohnVerheij/'),
            RELEASE.replace("uses: JohnVerheij/", "uses: &call JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "uses: JohnVerheij/assertions-ci/\\\n      JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "uses:   # the call\n      JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "uses: >-\n      JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "uses: |\n      JohnVerheij/"),
            RELEASE.replace("uses: JohnVerheij/", "uses:\n      >-\n        JohnVerheij/"),
            RELEASE.replace("    uses:", '    if: |\n      true\n    "uses":'),
            RELEASE.replace("jobs:\n", "env:\n  CALL: &call JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}\njobs:\n")
            .replace("uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}", "uses: *call"),
            RELEASE.replace("jobs:\n", "env:\n  CALL: &-call JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}\njobs:\n")
            .replace("    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}", "    uses: *-call"),
            "jobs:\n  build: { uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}, with: { release: true } }\n",
            "jobs:\n  build: { with: { release: true }, 'uses': \"JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}\" }\n",
            'jobs:\n  build: {"uses":"JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}"}\n',
            'jobs:\n  build: {"name":"Build","uses":"JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}"}\n',
            'jobs:\n  build: { name: "A #1", \'uses\':"JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}" }\n',
            'jobs:\n  build: {\n    name: Build, "uses":"JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}" }\n',
            'jobs:\n  build: { name: Build, "\\x75ses": "JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha}" }\n',
            "env: { &key uses : x }\njobs:\n  build: { name: Build, *key : JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha} }\n",
            "env: { CALL: &call JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{sha} }\njobs:\n  build:\n    uses: *call\n",
            RELEASE[:start] + "    with: { package: GrpcAssertions, release: true }\n" + RELEASE[end:],
            RELEASE[:start] + "    with: *inputs\n" + RELEASE[end:],
            RELEASE.replace("    with:", '    "with":'),
            RELEASE.replace("    with:", "    with :"),
            RELEASE.replace("      package:", '      "package":'),
            RELEASE.replace("'enforce'", "'enforce #1'"),
            RELEASE.replace("'enforce'", '"'),
            RELEASE.replace("'enforce'", "'enforce\""),
            RELEASE.replace("'enforce'", "enforce#1"),
            RELEASE.replace("'enforce'", '"enf\\x6frce"'),
            RELEASE.replace("'enforce'", "*mode"),
            RELEASE.replace("'enforce'", "[enforce]"),
            RELEASE.replace("      package: GrpcAssertions\n", "      package:\n        GrpcAssertions\n"),
            RELEASE.replace("      package: GrpcAssertions\n", "      package: Grpc\n        Assertions\n"),
            RELEASE.replace("'enforce'", "'enf\norce'"),
            RELEASE.replace("files: |\n", "files: |2\n"),
            RELEASE.replace("files: |\n", "files: >\n"),
            RELEASE.replace("      release: true\n", "      # the end of the value\n        build/B.targets\n      release: true\n"),
            RELEASE.replace("  build:\n", "  build: &build\n"),
            RELEASE[RELEASE.index("    with:"):] + "  last:\n",
            RELEASE + RELEASE[RELEASE.index("  build:"):].replace("build:", "second:").replace("GrpcAssertions", "Other"),
        ):
            with self.subTest(release=release):
                self.assertNotEqual(release, RELEASE)
                self.assertEqual(self.workflows(release=release), [f".github/workflows/release.yml: {fl.UNREADABLE_CALL}"])
        self.assertEqual(self.workflows(ci=quoted), [f".github/workflows/ci.yml: {fl.UNREADABLE_CALL}"])

    def test_more_spaces_after_uses_are_fine(self):
        self.assertEqual(self.workflows(release=RELEASE.replace("uses: ", "uses:   ")), [])

    def test_a_repository_without_the_workflows_or_without_a_call_is_fine(self):
        self.assertEqual(self.workflows(ci=None, release=None), [])
        self.assertEqual(self.workflows(ci=None, release="jobs:\n"), [])
        self.assertEqual(self.workflows(ci="jobs:\n", release="jobs:\n"), [])

    def test_a_missing_workflow_flagged_when_the_other_one_has_a_call(self):
        for present, missing in (("ci", "release"), ("release", "ci")):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as folder:
                _write(folder, f".github/workflows/{present}.yml", CI)
                self.assertEqual(fl.lint_workflows(folder),
                                 [f".github/workflows/{missing}.yml: no call of package-ci.yml, while {present}.yml has one"])

    def test_only_one_workflow_with_a_call_flagged(self):
        self.assertEqual(self.workflows(release="jobs:\n"),
                         [".github/workflows/release.yml: no call of package-ci.yml, while ci.yml has one"])
        self.assertEqual(self.workflows(ci=CI.replace("package-ci", '"package\\x2dci"')),
                         [".github/workflows/ci.yml: no call of package-ci.yml, while release.yml has one"])


class LayoutTests(_Base):
    """The inputs of package-ci.yml that say what the repository has, against its projects."""

    def repo(self, inputs="", projects=("src/DemoAssertions", "src/DemoAssertions.TUnit", "tests/DemoAssertions.TUnit.SmokeTest")):
        for project in projects:
            _write(self.dir, f"{project}/{project.partition('/')[2]}.csproj", "<Project />")
        _write(self.dir, ".github/workflows/ci.yml",
               f"jobs:\n  ci:\n    uses: JohnVerheij/assertions-ci/.github/workflows/package-ci.yml@{'a' * 40} # v1.2.3\n"
               f"    with:\n      package: DemoAssertions\n{inputs}")
        return fl.lint_layout(self.dir, "DemoAssertions")

    MORE = ("src/DemoAssertions", "src/DemoAssertions.MSTest", "src/DemoAssertions.Xunit.Aot", "tests/DemoAssertions.NUnit.SmokeTest")

    def test_the_defaults_are_a_core_and_a_tunit_adapter(self):
        self.assertEqual(self.repo(), [])
        self.assertEqual(self.repo("      has-core: true\n      adapters: TUnit\n      test-frameworks: ''\n"), [])

    def test_other_test_frameworks_are_named(self):
        self.assertEqual(self.repo("      adapters: Xunit.Aot MSTest\n      test-frameworks: NUnit\n", self.MORE), [])
        self.assertEqual(self.repo("      adapters: |\n        MSTest\n        Xunit.Aot\n      test-frameworks: NUnit\n", self.MORE), [])

    def test_names_that_package_layout_does_not_take_are_flagged(self):
        for value, shown in (("MSTest, Xunit.Aot", "MSTest, Xunit.Aot"), ("MSTest,Xunit.Aot", "MSTest,Xunit.Aot"),
                             ("MSTest-Xunit.Aot", "MSTest-Xunit.Aot"), ("MSTest Xunit.Aot MSTest", "MSTest MSTest Xunit.Aot"),
                             ("|\n        - MSTest\n        - Xunit.Aot", "- - MSTest Xunit.Aot")):
            with self.subTest(value=value):
                self.assertEqual(self.repo(f"      adapters: {value}\n      test-frameworks: NUnit\n", self.MORE),
                                 [f".github/workflows/ci.yml: input adapters of package-ci.yml is {shown}, for the projects in src and tests "
                                  "it is MSTest Xunit.Aot"])

    def test_a_tab_between_two_names_is_fine(self):
        for value in ("MSTest\tXunit.Aot", "|\n        MSTest\tXunit.Aot"):
            with self.subTest(value=value):
                self.assertEqual(self.repo(f"      adapters: {value}\n      test-frameworks: NUnit\n", self.MORE), [])

    def test_a_project_without_its_input_is_flagged(self):
        self.assertEqual(self.repo(projects=self.MORE), [
            ".github/workflows/ci.yml: input adapters of package-ci.yml is TUnit (the default), "
            "for the projects in src and tests it is MSTest Xunit.Aot",
            ".github/workflows/ci.yml: input test-frameworks of package-ci.yml is empty (the default), "
            "for the projects in src and tests it is NUnit"])

    def test_an_input_without_its_project_is_flagged(self):
        self.assertEqual(self.repo("      adapters: TUnit NUnit\n      has-core: false\n"), [
            ".github/workflows/ci.yml: input has-core of package-ci.yml is false, for the projects in src and tests it is true",
            ".github/workflows/ci.yml: input adapters of package-ci.yml is NUnit TUnit, for the projects in src and tests it is TUnit"])

    def test_a_test_project_without_a_smoke_test_is_flagged(self):
        self.assertEqual(self.repo(projects=("src/DemoAssertions", "src/DemoAssertions.TUnit", "tests/DemoAssertions.Tests",
                                             "tests/DemoAssertions.TUnit.Tests", "tests/DemoAssertions.TUnit.SnapshotTests",
                                             "tests/DemoAssertions.Xunit.Aot.Tests")), [
            ".github/workflows/ci.yml: input test-frameworks of package-ci.yml is empty (the default), "
            "for the projects in src and tests it is Xunit.Aot"])

    def test_what_another_check_reports_is_not_flagged(self):
        self.assertEqual(self.repo("      adapters: ${{ vars.ADAPTERS }}\n"), [])
        self.assertEqual(self.repo("      adapters: {}\n"), [])
        _write(self.dir, ".github/workflows/ci.yml", "jobs: {}\n")
        self.assertEqual(fl.lint_layout(self.dir, "DemoAssertions"), [])

    def publish(self, step, projects=MORE):
        """The issues of a release.yml with this step, in a repository whose ci.yml is right for MORE."""
        _write(self.dir, ".github/workflows/release.yml", f"jobs:\n  publish:\n    steps:\n{step}")
        return self.repo("      adapters: MSTest Xunit.Aot\n      test-frameworks: NUnit\n", projects)

    USES = f"uses: JohnVerheij/assertions-ci/.github/actions/package-publish@{'a' * 40} # v1.2.3\n"
    WITH = "        with:\n          package: DemoAssertions\n          version: ${{ needs.build.outputs.version }}\n"

    def test_the_publish_step_names_the_same_adapters(self):
        named = self.WITH + "          adapters: MSTest Xunit.Aot\n"
        self.assertEqual(self.publish(f"      - name: Publish\n        {self.USES}{named}"), [])
        self.assertEqual(self.publish(f"      - {self.USES}{named}      - run: echo adapters\n"), [])

    def test_a_publish_step_without_the_adapters_is_flagged(self):
        issue = (".github/workflows/release.yml: input adapters of package-publish is TUnit (the default), "
                 "for the projects in src and tests it is MSTest Xunit.Aot")
        self.assertEqual(self.publish(f"      - name: Publish\n        {self.USES}{self.WITH}"), [issue])
        self.assertEqual(self.publish(f"      - name: Publish\n        {self.USES}        env:\n          with:\n{self.WITH}"), [issue])
        self.assertEqual(self.publish(f"      # package-publish checks the tag\n      - {self.USES}{self.WITH}"), [issue])

    def test_a_publish_step_for_another_core_is_flagged(self):
        self.assertEqual(self.publish(f"      - {self.USES}{self.WITH}          adapters: MSTest Xunit.Aot\n          has-core: 'false'\n"), [
            ".github/workflows/release.yml: input has-core of package-publish is false, for the projects in src and tests it is true"])

    def test_a_publish_step_for_another_package_is_flagged(self):
        named = self.WITH.replace("package: Demo", "package: Other") + "          adapters: MSTest Xunit.Aot\n"
        self.assertEqual(self.publish(f"      - {self.USES}{named}"), [
            ".github/workflows/release.yml: input package of package-publish is OtherAssertions, for the projects in src and tests it is DemoAssertions"])

    def test_an_expression_in_a_publish_step_is_flagged(self):
        step = f"      - {self.USES}{self.WITH}          adapters: ${{{{ vars.ADAPTERS }}}}\n"
        self.assertEqual(self.publish(step), [
            ".github/workflows/release.yml: input adapters of package-publish is an expression; write the value itself"])

    def test_a_publish_step_that_cannot_be_read_is_flagged(self):
        step = f"      - {self.USES}{self.WITH}"
        for name, steps in (("a flow value", f"      - {self.USES}        with:\n          adapters: {{}}\n"),
                            ("no with", f"      - name: Publish\n        {self.USES}      - name: Next\n{self.WITH}"),
                            ("with above uses", f"      - name: Publish\n{self.WITH}        {self.USES}"),
                            ("a quoted key", step.replace("uses:", '"uses":')),
                            ("a value on the next line", step.replace("uses: ", "uses:\n          ")),
                            ("two calls", step * 2)):
            with self.subTest(name):
                self.assertEqual(self.publish(steps), [f".github/workflows/release.yml: {fl.UNREADABLE_PUBLISH}"])


class SpellingTests(_Base):
    def test_prose_british_spelling_flagged(self):
        issues = fl.british_spellings("The behaviour is documented.", "README.md")
        self.assertEqual(issues, ["README.md:1: British spelling 'behaviour' (use American English)"])

    def test_every_stem_flagged(self):
        text = "initialise behaviour recognised artefact honours normalised cancelled serialised colour favour licence"
        self.assertEqual(len(fl.british_spellings(text, "x.md")), 11)

    def test_every_ise_stem_and_suffix_flagged(self):
        words = ("organise synchronised customising optimisation utilises prioritised summariser categorisations "
                 "serialisable initialisers centre")
        issues = fl.british_spellings(words, "x.md")
        self.assertEqual(len(issues), 11, issues)

    def test_ise_stem_without_an_ise_ending_is_not_flagged(self):
        self.assertEqual(fl.british_spellings("an organism, a realistic test, an initialism", "x.md"), [])

    def test_analyse_forms_flagged(self):
        issues = fl.british_spellings("analyse analysed analysing analyser analysers", "x.md")
        self.assertEqual(len(issues), 5, issues)

    def test_analysis_and_its_plural_pass(self):
        self.assertEqual(fl.british_spellings("one analysis, two analyses, analyzed", "x.md"), [])

    def test_lowercase_inside_a_word_flagged(self):
        self.assertTrue(_matches(fl.british_spellings("no misbehaviour here", "x.md"), "'behaviour'"))

    def test_sentence_start_capital_flagged(self):
        self.assertTrue(_matches(fl.british_spellings("Done. Cancelled runs stop.", "x.md"), "'Cancelled'"))

    def test_camel_case_identifier_exempt(self):
        self.assertEqual(fl.british_spellings("call `IsCancelled()` first", "x.md"), [])

    def test_function_call_exempt(self):
        self.assertEqual(fl.british_spellings("if: ${{ !cancelled() }}", "ci.yml"), [])

    def test_word_before_a_space_and_parenthesis_is_prose(self):
        self.assertTrue(_matches(fl.british_spellings("runs are cancelled (rarely)", "x.md"), "'cancelled'"))

    def test_member_access_identifier_exempt(self):
        self.assertEqual(fl.british_spellings("StatusCode.Cancelled maps to 1", "x.md"), [])

    def test_underscore_joined_names_exempt(self):
        text = "Status_Cancelled_Fails, cancelled_runs and run_cancelled"
        self.assertEqual(fl.british_spellings(text, "x.md"), [])

    def test_capital_after_a_digit_exempt(self):
        self.assertEqual(fl.british_spellings("use Utf8Serialiser here", "x.md"), [])

    def test_capitalized_word_in_csharp_exempt(self):
        self.assertEqual(fl.british_spellings('Assert.That(state).IsEqualTo("Cancelled");', "Tests.cs"), [])

    def test_capitalized_prose_word_outside_csharp_flagged(self):
        self.assertTrue(_matches(fl.british_spellings('state: "Cancelled"', "x.md"), "'Cancelled'"))

    def test_lowercase_word_in_csharp_flagged(self):
        self.assertTrue(_matches(fl.british_spellings("// the run is cancelled", "Tests.cs"), "'cancelled'"))

    def test_line_numbers_reported(self):
        issues = fl.british_spellings("fine\nfine\ncolour", "x.md")
        self.assertTrue(_matches(issues, "x.md:3:"))

    def test_lint_spelling_skips_history_baselines_and_binaries(self):
        files = [
            _write(self.dir, "CHANGELOG.md", "behaviour"),
            _write(self.dir, "tests/P.Tests/Snapshots/Api.expected.txt", "behaviour"),
            _write(self.dir, "tests/P.Tests/Api.verified.txt", "behaviour"),
            _write(self.dir, "LICENSE", "licence"),
            _write(self.dir, "src/P/packages.lock.json", "colour"),
            _write(self.dir, "image.png", "behaviour"),
        ]
        self.assertEqual(fl.lint_spelling(self.dir, files), [])

    def test_lint_spelling_checks_dotfiles_and_sources(self):
        files = [_write(self.dir, ".editorconfig", "# artefact"), _write(self.dir, "src/P/A.cs", "// colour")]
        self.assertEqual(len(fl.lint_spelling(self.dir, files)), 2)

    def test_lint_spelling_skips_missing_and_undecodable_files(self):
        path = os.path.join(self.dir, "bad.md")
        with open(path, "wb") as handle:
            handle.write(b"\xff\xfe\xfa behaviour")
        self.assertEqual(fl.lint_spelling(self.dir, ["bad.md", "gone.md"]), [])

    def test_tracked_files_without_git_walks_the_folder(self):
        _write(self.dir, "a/b.md", "x")
        self.assertIn("a/b.md", fl._tracked_files(self.dir))

    def test_folder_walk_skips_git_and_the_shared_clone(self):
        _write(self.dir, "a/b.md", "x")
        _write(self.dir, ".git/HEAD.md", "x")
        _write(self.dir, ".assertions-ci/scripts/family_lint.py", "x")
        with mock.patch.object(fl.subprocess, "run", side_effect=OSError):
            self.assertEqual(fl._tracked_files(self.dir), ["a/b.md"])


ADAPTER_CSPROJ = "<Project><PropertyGroup><Version>0.4.2</Version></PropertyGroup></Project>"
PROPS = '<Project><ItemGroup><PackageVersion Include="TUnit" Version="1.83.0" /></ItemGroup></Project>'
FAMILY_LIST = "\n".join(f"- {name}.TUnit" for name in fl.FAMILY)
SECURITY = """# Security

## Supported versions

| Version line | Status | Receives security fixes |
|---|---|---|
| `0.4.x` | **Current** | Yes |
| `0.3.x` | Previous stable | Yes |
"""


class ReadmeFactsTests(_Base):
    def repo(self, root_readme="**Requirements:** TUnit 1.83.0 or later.", adapter_readme=None, security=SECURITY,
             props=PROPS, csproj=None):
        _write(self.dir, "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj", csproj or ADAPTER_CSPROJ)
        if props is not None:
            _write(self.dir, "Directory.Packages.props", props)
        if root_readme is not None:
            _write(self.dir, "README.md", root_readme)
        if adapter_readme is None:
            adapter_readme = "**Requirements:** TUnit 1.83.0 or later.\n" + FAMILY_LIST
        _write(self.dir, "src/GrpcAssertions.TUnit/README.md", adapter_readme)
        if security is not None:
            _write(self.dir, "SECURITY.md", security)
        return fl.lint_readme_facts(self.dir, "GrpcAssertions")

    def test_conforming_repo_has_no_issues(self):
        self.assertEqual(self.repo(), [])

    def test_package_found(self):
        self.repo()
        self.assertEqual(fl.package_of(self.dir), "GrpcAssertions")

    def test_package_absent(self):
        self.assertIsNone(fl.package_of(self.dir))

    def test_a_package_that_does_not_pack_has_nothing_to_compare(self):
        project = "<Project><PropertyGroup><IsPackable>false</IsPackable><Version>1.0.0</Version></PropertyGroup></Project>"
        self.assertEqual(self.repo(csproj=project, root_readme="No floor."), [])
        self.assertEqual(fl.lint_frameworks(self.dir, "GrpcAssertions"), [])

    CENTRAL = """<Project><ItemGroup>
  <PackageVersion Include="TUnit" Version="1.96.0" />
  <PackageVersion Include="NUnit" Version="5.1.0" />
  <PackageVersion Include="xunit.v3.extensibility.core" Version="4.0.4" />
  <PackageVersion Include="xunit.v3.extensibility.core.aot" Version="4.0.4" />
</ItemGroup></Project>"""

    def core_repo(self, root_readme, **adapter_readmes):
        _write(self.dir, "Directory.Packages.props", self.CENTRAL)
        _write(self.dir, "README.md", root_readme)
        _write(self.dir, "src/CoreAssertions/CoreAssertions.csproj", "<Project />")
        for name, readme in adapter_readmes.items():
            name = "CoreAssertions." + name.replace("_", ".")
            _write(self.dir, f"src/{name}/{name}.csproj", "<Project />")
            _write(self.dir, f"src/{name}/README.md", readme)
        return fl.lint_readme_facts(self.dir, "CoreAssertions")

    def test_the_minimum_of_every_test_framework_is_checked(self):
        xunit = "xUnit.net v3 4.0.4 or later"
        good = f"NUnit 5.1.0 or later\n{xunit}\n"
        self.assertEqual(self.core_repo(good, NUnit="NUnit 5.1.0 or later", Xunit=xunit, Xunit_Aot=xunit), [])
        self.assertEqual(self.core_repo("NUnit 5.0.0 or later", NUnit="No floor.", Xunit=xunit, Xunit_Aot="xUnit.net v3 4.0.3 or later"), [
            "README.md: NUnit minimum 5.0.0 differs from the central NUnit version 5.1.0",
            "src/CoreAssertions.NUnit/README.md: no 'NUnit X.Y.Z or later' line (the NUnit minimum)",
            "README.md: no 'xUnit.net v3 X.Y.Z or later' line (the xUnit.net v3 minimum)",
            "src/CoreAssertions.Xunit.Aot/README.md: xUnit.net v3 minimum 4.0.3 differs from the central xUnit.net v3 version 4.0.4"])

    def test_a_test_framework_with_a_package_and_no_central_version_is_flagged(self):
        readme = "MSTest 4.5.3 or later"
        self.assertEqual(self.core_repo(readme, MSTest=readme), [
            "Directory.Packages.props: no version of MSTest.TestFramework, the minimum of CoreAssertions.MSTest"])

    def test_a_missing_readme_is_flagged_for_any_adapter(self):
        self.core_repo("", Other="")
        os.remove(os.path.join(self.dir, "src", "CoreAssertions.Other", "README.md"))
        self.assertEqual(fl.lint_readme_facts(self.dir, "CoreAssertions"), ["src/CoreAssertions.Other/README.md: missing"])

    def test_a_project_example_has_the_sdk_of_the_minimum(self):
        self.CENTRAL = '<Project><ItemGroup><PackageVersion Include="MSTest.TestFramework" Version="4.5.3" /></ItemGroup></Project>'
        example = 'MSTest 4.5.3 or later\n```xml\n<Project Sdk="MSTest.Sdk/%s">\n</Project>\n```\n'
        self.assertEqual(self.core_repo(example % "4.5.3", MSTest=example % "4.5.3"), [])
        self.assertEqual(self.core_repo(example % "4.5.3", MSTest=example % "4.5.2"), [
            "src/CoreAssertions.MSTest/README.md: MSTest.Sdk 4.5.2 differs from the central MSTest version 4.5.3"])

    def test_a_test_framework_without_a_package_has_the_version_of_the_test_projects(self):
        for name, title in (("xunit.v3", "xUnit.net v3"), ("xunit.v3.aot", "xUnit.net v3"), ("MSTest", "MSTest")):
            with self.subTest(name=name):
                self.CENTRAL = f'<Project><ItemGroup><PackageVersion Include="{name}" Version="4.0.4" /></ItemGroup></Project>'
                self.assertEqual(self.core_repo(f"{title} 4.0.4 or later"), [])
                self.assertEqual(self.core_repo(f"{title} 3.1.0 or later"),
                                 [f"README.md: {title} minimum 3.1.0 differs from the central {title} version 4.0.4"])

    def test_a_test_framework_without_a_package_is_checked_where_it_is_named(self):
        self.assertEqual(self.core_repo("TUnit 1.90.0 or later"),
                         ["README.md: TUnit minimum 1.90.0 differs from the central TUnit version 1.96.0"])
        self.assertEqual(self.core_repo("Tests with TUnit."), [])

    def test_floor_mismatch_flagged(self):
        issues = self.repo(root_readme="TUnit 1.81.10 or later")
        self.assertEqual(issues, ["README.md: TUnit minimum 1.81.10 differs from the central TUnit version 1.83.0"])

    def test_a_central_version_in_a_comment_does_not_count(self):
        version = '<PackageVersion Include="TUnit" Version="%s" />'
        for props in (f"{version % '1.83.0'}<!-- {version % '1.82.0'} -->", f"<!--\n{version % '1.82.0'}\n-->{version % '1.83.0'}"):
            with self.subTest(props=props):
                self.assertEqual(self.repo(root_readme="TUnit 1.83.0 or later", props=props), [])

    def test_core_readme_floor_checked_when_present(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "TUnit 1.81.16 or later")
        self.assertTrue(_matches(self.repo(), "src/GrpcAssertions/README.md: TUnit minimum 1.81.16"))

    def test_core_readme_without_floor_is_fine(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "No TUnit line here.")
        self.assertEqual(self.repo(), [])

    def test_required_readme_without_floor_flagged(self):
        self.assertTrue(_matches(self.repo(root_readme="No floor."), "README.md: no 'TUnit X.Y.Z or later' line"))

    def test_missing_root_readme_flagged(self):
        self.assertTrue(_matches(self.repo(root_readme=None), "README.md: missing"))

    def test_an_adapter_without_the_central_version_of_tunit_flagged(self):
        issue = "Directory.Packages.props: no version of TUnit, the minimum of GrpcAssertions.TUnit"
        self.assertEqual(self.repo(root_readme="TUnit 9.9.9 or later", props=None), [issue])
        self.assertEqual(self.repo(root_readme="TUnit 9.9.9 or later", props="<Project />"), [issue])

    def test_family_list_missing_sibling_flagged(self):
        readme = "TUnit 1.83.0 or later\n" + FAMILY_LIST.replace("- TimeAssertions.TUnit", "")
        issues = self.repo(adapter_readme=readme)
        self.assertEqual(issues, ["src/GrpcAssertions.TUnit/README.md: family list does not name TimeAssertions.TUnit"])

    def test_family_list_need_not_name_itself(self):
        readme = "TUnit 1.83.0 or later\n" + FAMILY_LIST.replace("- GrpcAssertions.TUnit", "")
        self.assertEqual(self.repo(adapter_readme=readme), [])

    def test_security_old_first_row_flagged(self):
        issues = self.repo(security=SECURITY.replace("`0.4.x`", "`0.3.x`", 1))
        self.assertEqual(issues, ["SECURITY.md: first supported version line is 0.3.x, the package version is 0.4.x"])

    def test_security_reads_the_version_as_the_version_gate_does(self):
        project = ('<Project><!-- <Version>1.0.0</Version> --><ItemGroup><PackageReference Include="A"><Version>2.0.0</Version>'
                   '</PackageReference></ItemGroup><PropertyGroup Condition=""><Version> 0.{}.0 </Version></PropertyGroup></Project>')
        self.assertEqual(self.repo(csproj=project.format(4)), [])
        self.assertEqual(self.repo(csproj=project.format(5)),
                         ["SECURITY.md: first supported version line is 0.4.x, the package version is 0.5.x"])

    def test_security_of_a_preview_names_the_latest_release(self):
        preview = "<Project><PropertyGroup><Version>0.5.0-preview.1</Version></PropertyGroup></Project>"
        _write(self.dir, "CHANGELOG.md", "## [Unreleased]\n\n## [0.5.0-preview.1] - 2026-06-02: x\n\n## [0.4.1] - 2026-06-01: x\n\n"
               "## [0.4.0] - 2026-05-01: x\n")
        self.assertEqual(self.repo(csproj=preview), [])
        self.assertEqual(self.repo(csproj=preview, security=SECURITY.replace("`0.4.x`", "`0.5.x`", 1)),
                         ["SECURITY.md: first supported version line is 0.5.x, the latest release in CHANGELOG.md is 0.4.x"])

    def test_security_of_a_first_preview_names_its_own_line(self):
        preview = "<Project><PropertyGroup><Version>0.4.0-preview.1</Version></PropertyGroup></Project>"
        self.assertEqual(self.repo(csproj=preview), [])
        _write(self.dir, "CHANGELOG.md", "## [Unreleased]\n\n## [0.4.0-preview.1] - 2026-06-02: x\n")
        self.assertEqual(self.repo(csproj=preview), [])
        self.assertEqual(self.repo(csproj=preview, security=SECURITY.replace("`0.4.x`", "`0.3.x`", 1)),
                         ["SECURITY.md: first supported version line is 0.3.x, the package version is 0.4.x"])

    def test_security_without_table_flagged(self):
        self.assertTrue(_matches(self.repo(security="# Security\n"), "no supported-versions table"))

    def test_security_missing_file_skipped(self):
        self.assertEqual(self.repo(security=None), [])


FRAMEWORKS_CSPROJ = "<Project><PropertyGroup><TargetFrameworks>{}</TargetFrameworks></PropertyGroup></Project>"
NET_BADGE = "[![.NET](https://img.shields.io/badge/.NET-{}-512BD4.svg)](https://dotnet.microsoft.com/)"
REQUIREMENTS = "**Requirements:** TUnit 1.83.0 or later, .NET 10 or .NET 11."


class FrameworkTests(_Base):
    def repo(self, frameworks="net10.0;net11.0", badge="10.0%20%7C%2011.0", requirements=REQUIREMENTS,
             adapter_badge=None):
        _write(self.dir, "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj", FRAMEWORKS_CSPROJ.format(frameworks))
        root = (NET_BADGE.format(badge) + "\n" if badge else "") + (requirements or "")
        _write(self.dir, "README.md", root)
        adapter = adapter_badge if adapter_badge is not None else badge
        _write(self.dir, "src/GrpcAssertions.TUnit/README.md",
               (NET_BADGE.format(adapter) + "\n" if adapter else "") + (requirements or ""))
        return fl.lint_frameworks(self.dir, "GrpcAssertions")

    def test_conforming_repo_has_no_issues(self):
        self.assertEqual(self.repo(), [])

    def test_badge_order_and_spaces_do_not_matter(self):
        self.assertEqual(self.repo(badge="11.0%20|%2010.0"), [])

    def test_adapter_without_frameworks_skips_the_check(self):
        _write(self.dir, "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj", ADAPTER_CSPROJ)
        _write(self.dir, "README.md", "no badge")
        self.assertEqual(fl.lint_frameworks(self.dir, "GrpcAssertions"), [])

    def test_missing_adapter_project_skips_the_check(self):
        self.assertEqual(fl.lint_frameworks(self.dir, "GrpcAssertions"), [])

    def test_project_with_other_frameworks_flagged(self):
        _write(self.dir, "tests/GrpcAssertions.Tests/GrpcAssertions.Tests.csproj", FRAMEWORKS_CSPROJ.format("net10.0"))
        self.assertEqual(self.repo(), ["tests/GrpcAssertions.Tests/GrpcAssertions.Tests.csproj: target frameworks "
                                       "net10.0 differ from net10.0;net11.0 of "
                                       "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj"])

    def test_without_a_tunit_adapter_the_core_and_every_adapter_count(self):
        for name in ("CoreAssertions", "CoreAssertions.MSTest", "CoreAssertions.NUnit"):
            _write(self.dir, f"src/{name}/{name}.csproj", FRAMEWORKS_CSPROJ.format("net10.0;net11.0"))
        good = NET_BADGE.format("10.0%20%7C%2011.0") + "\n**Requirements:** .NET 10 or .NET 11."
        for name in ("README.md", "src/CoreAssertions.MSTest/README.md"):
            _write(self.dir, name, good)
        _write(self.dir, "src/CoreAssertions/README.md", "No badge.")
        _write(self.dir, "src/CoreAssertions.NUnit/README.md", "No badge.")
        _write(self.dir, "tests/A/A.csproj", FRAMEWORKS_CSPROJ.format("net10.0"))
        self.assertEqual(fl.lint_frameworks(self.dir, "CoreAssertions"), [
            "tests/A/A.csproj: target frameworks net10.0 differ from net10.0;net11.0 of src/CoreAssertions/CoreAssertions.csproj",
            "src/CoreAssertions.NUnit/README.md: no .NET badge (img.shields.io/badge/.NET-...) naming 10.0 | 11.0",
            "src/CoreAssertions.NUnit/README.md: no requirements line names a .NET version (the packages target 10.0 | 11.0)"])

    def test_the_minimum_of_any_test_framework_makes_a_requirements_line(self):
        for line in ("MSTest 4.5.3 or later on .NET 10", "NUnit 5.1.0 or later on .NET 10", "xUnit.net v3 4.0.4 or later, .NET 10"):
            with self.subTest(line):
                self.assertEqual(self.repo(requirements=line)[0],
                                 "README.md: the requirements line names .NET 10, the packages target .NET 10, 11")

    def test_one_of_the_requirements_lines_names_the_versions(self):
        self.assertEqual(self.repo(requirements="- TUnit 1.83.0 or later\n\n**Requirements:** .NET 10 or .NET 11."), [])

    def roslyn(self, body: str) -> list[str]:
        """Lint a repository with one more project, src/A/A.csproj, that targets netstandard2.0 and has the given body
        after its framework."""
        _write(self.dir, "src/A/A.csproj",
               "<Project><PropertyGroup><TargetFramework>netstandard2.0</TargetFramework></PropertyGroup>" + body
               + "</Project>")
        return self.repo()

    ORDINARY = ["src/A/A.csproj: target frameworks netstandard2.0 differ from net10.0;net11.0 of "
                "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj"]

    def test_roslyn_component_targets_netstandard20(self):
        self.assertEqual(self.roslyn("<PropertyGroup><IsRoslynComponent>true</IsRoslynComponent></PropertyGroup>"), [])

    def test_roslyn_component_name_and_value_ignore_case_and_tag_whitespace(self):
        self.assertEqual(self.roslyn("<PropertyGroup><isroslyncomponent >TRUE</isroslyncomponent ></PropertyGroup>"), [])

    def test_roslyn_component_with_the_msbuild_namespace(self):
        _write(self.dir, "src/A/A.csproj",
               "<Project xmlns=\"http://schemas.microsoft.com/developer/msbuild/2003\"><PropertyGroup>"
               "<TargetFramework>netstandard2.0</TargetFramework><IsRoslynComponent>true</IsRoslynComponent>"
               "</PropertyGroup></Project>")
        self.assertEqual(self.repo(), [])

    def test_roslyn_component_with_an_empty_condition(self):
        self.assertEqual(self.roslyn("<PropertyGroup Condition=\"\"><IsRoslynComponent Condition=\"\">true"
                                     "</IsRoslynComponent></PropertyGroup>"), [])

    def test_last_unconditional_roslyn_component_declaration_wins(self):
        self.assertEqual(self.roslyn("<PropertyGroup><IsRoslynComponent>false</IsRoslynComponent></PropertyGroup>"
                                     "<PropertyGroup><IsRoslynComponent>true</IsRoslynComponent></PropertyGroup>"), [])
        self.assertEqual(self.roslyn("<PropertyGroup><IsRoslynComponent>true</IsRoslynComponent></PropertyGroup>"
                                     "<PropertyGroup><IsRoslynComponent>false</IsRoslynComponent></PropertyGroup>"),
                         self.ORDINARY)

    def test_roslyn_component_with_other_frameworks_flagged(self):
        _write(self.dir, "src/GrpcAssertions.Generator/GrpcAssertions.Generator.csproj",
               "<Project><PropertyGroup><TargetFrameworks>net10.0;net11.0</TargetFrameworks>"
               "<IsRoslynComponent>True</IsRoslynComponent></PropertyGroup></Project>")
        self.assertEqual(self.repo(), ["src/GrpcAssertions.Generator/GrpcAssertions.Generator.csproj: a Roslyn component "
                                       "targets netstandard2.0, the target the C# compiler loads it from; it targets "
                                       "net10.0;net11.0"])

    def test_values_other_than_true_are_an_ordinary_project(self):
        for value in ["<IsRoslynComponent>false</IsRoslynComponent>", "<IsRoslynComponent />",
                      "<IsRoslynComponent> true </IsRoslynComponent>", "<IsRoslynComponent>true<Foo /></IsRoslynComponent>",
                      "<IsRoslynComponent>$(Generator)</IsRoslynComponent>",
                      "<!-- <IsRoslynComponent>true</IsRoslynComponent> -->"]:
            with self.subTest(value=value):
                self.assertEqual(self.roslyn("<PropertyGroup>" + value + "</PropertyGroup>"), self.ORDINARY)

    def test_conditioned_declarations_are_an_ordinary_project(self):
        for body in ["<PropertyGroup><IsRoslynComponent Condition=\"'$(X)' == 'y'\">true</IsRoslynComponent>"
                     "</PropertyGroup>",
                     "<PropertyGroup Condition=\"'$(X)' == 'y'\"><IsRoslynComponent>true</IsRoslynComponent>"
                     "</PropertyGroup>",
                     "<PropertyGroup><IsRoslynComponent>true</IsRoslynComponent></PropertyGroup>"
                     "<PropertyGroup><IsRoslynComponent Condition=\"'$(X)' == 'y'\">false</IsRoslynComponent>"
                     "</PropertyGroup><PropertyGroup><IsRoslynComponent>false</IsRoslynComponent></PropertyGroup>"]:
            with self.subTest(body=body):
                self.assertEqual(self.roslyn(body), self.ORDINARY)

    def test_declarations_outside_a_project_property_group_are_an_ordinary_project(self):
        for body in ["<Choose><When Condition=\"'$(X)' == 'y'\"><PropertyGroup /></When><Otherwise><PropertyGroup>"
                     "<IsRoslynComponent>true</IsRoslynComponent></PropertyGroup></Otherwise></Choose>",
                     "<Target Name=\"T\"><PropertyGroup><IsRoslynComponent>true</IsRoslynComponent></PropertyGroup>"
                     "</Target>",
                     "<ItemGroup><None Include=\"x\"><IsRoslynComponent>true</IsRoslynComponent></None></ItemGroup>"]:
            with self.subTest(body=body):
                self.assertEqual(self.roslyn(body), self.ORDINARY)

    def test_malformed_project_file_is_an_ordinary_project(self):
        _write(self.dir, "src/A/A.csproj",
               "<Project><PropertyGroup><TargetFramework>netstandard2.0</TargetFramework>"
               "<IsRoslynComponent>true</IsRoslynComponent></PropertyGroup>")
        self.assertEqual(self.repo(), self.ORDINARY)

    def test_project_in_another_order_is_fine(self):
        _write(self.dir, "src/GrpcAssertions/GrpcAssertions.csproj", FRAMEWORKS_CSPROJ.format(" net11.0; net10.0; "))
        self.assertEqual(self.repo(), [])

    def test_project_that_inherits_or_conditions_its_frameworks_is_skipped(self):
        _write(self.dir, "tests/A/A.csproj", "<Project><PropertyGroup /></Project>")
        _write(self.dir, "tests/B/B.csproj",
               "<Project><PropertyGroup><TargetFrameworks Condition=\"'$(X)' == ''\">net8.0</TargetFrameworks>"
               "</PropertyGroup></Project>")
        self.assertEqual(self.repo(), [])

    def test_single_framework_element_is_read(self):
        _write(self.dir, "tests/A/A.csproj", "<Project><PropertyGroup><TargetFramework>net9.0</TargetFramework>"
                                             "</PropertyGroup></Project>")
        self.assertTrue(_matches(self.repo(), "tests/A/A.csproj: target frameworks net9.0 differ"))

    def test_empty_commented_or_mismatched_elements_count_as_none(self):
        _write(self.dir, "tests/A/A.csproj", "<Project><PropertyGroup><TargetFrameworks></TargetFrameworks>"
                                             "</PropertyGroup></Project>")
        _write(self.dir, "tests/B/B.csproj", "<Project><!-- <TargetFrameworks>net8.0</TargetFrameworks> -->"
                                             "<PropertyGroup /></Project>")
        _write(self.dir, "tests/C/C.csproj", "<Project><PropertyGroup><TargetFramework>net8.0</TargetFrameworks>"
                                             "</PropertyGroup></Project>")
        self.assertEqual(self.repo(), [])

    def test_badge_with_a_named_color_or_underscores_is_read(self):
        self.assertEqual(self.repo(badge="10.0_%7C_11.0"), [])
        _write(self.dir, "src/GrpcAssertions/README.md", "![.NET](https://img.shields.io/badge/.NET-10.0-blue)")
        self.assertEqual(self.repo(), ["src/GrpcAssertions/README.md: .NET badge names 10.0, "
                                       "the packages target 10.0 | 11.0"])

    def test_frameworks_without_a_net_version_check_only_the_projects(self):
        self.assertEqual(self.repo(frameworks="netstandard2.0", badge=None, requirements="TUnit 1.83.0 or later"), [])

    def test_badge_that_misses_a_version_flagged(self):
        issues = self.repo(badge="10.0")
        self.assertEqual(issues, ["README.md: .NET badge names 10.0, the packages target 10.0 | 11.0",
                                  "src/GrpcAssertions.TUnit/README.md: .NET badge names 10.0, "
                                  "the packages target 10.0 | 11.0"])

    def test_required_readme_without_badge_flagged(self):
        issues = self.repo(adapter_badge="")
        self.assertEqual(issues, ["src/GrpcAssertions.TUnit/README.md: no .NET badge "
                                  "(img.shields.io/badge/.NET-...) naming 10.0 | 11.0"])

    def test_core_readme_badge_checked_when_present(self):
        _write(self.dir, "src/GrpcAssertions/README.md", NET_BADGE.format("10.0"))
        self.assertEqual(self.repo(), ["src/GrpcAssertions/README.md: .NET badge names 10.0, "
                                       "the packages target 10.0 | 11.0"])

    def test_core_readme_without_badge_or_requirements_is_fine(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "TUnit 1.83.0 or later, needed by the adapter only.")
        self.assertEqual(self.repo(), [])

    def test_requirements_line_with_another_version_flagged(self):
        issues = self.repo(requirements="**Requirements:** TUnit 1.83.0 or later, .NET 10.")
        self.assertEqual(issues, ["README.md: the requirements line names .NET 10, the packages target .NET 10, 11",
                                  "src/GrpcAssertions.TUnit/README.md: the requirements line names .NET 10, "
                                  "the packages target .NET 10, 11"])

    def test_required_requirements_line_without_net_version_flagged(self):
        issues = self.repo(requirements="**Requirements:** TUnit 1.83.0 or later.")
        self.assertEqual(issues, [f"{name}: no requirements line names a .NET version (the packages target 10.0 | 11.0)"
                                  for name in ("README.md", "src/GrpcAssertions.TUnit/README.md")])

    def test_required_readme_without_a_requirements_line_flagged(self):
        issues = self.repo(requirements="Works with .NET 10 and .NET 11.")
        self.assertTrue(_matches(issues, "README.md: no requirements line names a .NET version"))
        self.assertEqual(len(issues), 2)

    def test_core_requirements_line_is_checked_when_it_names_a_version(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "Targets .NET 9; the adapter needs TUnit 1.83.0 or later.")
        self.assertTrue(_matches(self.repo(), "src/GrpcAssertions/README.md: the requirements line names .NET 9"))

    def test_requirements_label_without_a_tunit_minimum_is_checked(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "**Requirements:** .NET 9. No dependencies beyond the BCL.")
        self.assertEqual(self.repo(), ["src/GrpcAssertions/README.md: the requirements line names .NET 9, "
                                       "the packages target .NET 10, 11"])

    def test_requirements_label_naming_every_version_is_fine(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "**Requirements:** .NET 10 or .NET 11. No dependencies.")
        self.assertEqual(self.repo(), [])

    def test_plain_requirements_label_at_line_start_is_checked(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "Requirements: .NET 9.\n\n- Requirements: .NET 9 too.")
        self.assertEqual(self.repo(), ["src/GrpcAssertions/README.md: the requirements line names .NET 9, "
                                       "the packages target .NET 10, 11"] * 2)

    def test_requirements_word_inside_a_sentence_is_not_a_requirements_line(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "Older tools had other Requirements: .NET 9 among them.")
        self.assertEqual(self.repo(), [])

    def test_optional_requirements_label_without_net_version_is_fine(self):
        _write(self.dir, "src/GrpcAssertions/README.md", "**Requirements:** no dependencies beyond the BCL.")
        self.assertEqual(self.repo(), [])

    def test_missing_readme_is_left_to_the_minimum_check(self):
        self.repo()
        os.remove(os.path.join(self.dir, "README.md"))
        self.assertEqual(fl.lint_frameworks(self.dir, "GrpcAssertions"), [])


class MainTests(_Base):
    def test_conforming_repo_exits_zero(self):
        _write(self.dir, "CHANGELOG.md", VALID)
        _write(self.dir, "README.md", NET_BADGE.format("11.0") + "\nNUnit 5.1.0 or later on .NET 11")
        _write(self.dir, "src/DemoAssertions.NUnit/README.md", NET_BADGE.format("11.0") + "\nNUnit 5.1.0 or later on .NET 11")
        _write(self.dir, "src/DemoAssertions.NUnit/DemoAssertions.NUnit.csproj", 
               FRAMEWORKS_CSPROJ.format("net11.0").replace("<Project>", "<Project><PropertyGroup><Version>1.1.0</Version></PropertyGroup>"))
        _write(self.dir, "SECURITY.md", SECURITY.replace("0.4", "1.1"))
        _write(self.dir, "Directory.Packages.props", '<PackageVersion Include="NUnit" Version="5.1.0" />')
        with mock.patch.object(fl.family_sync, "check", return_value=[]) as check:
            self.assertEqual(fl.main(["family_lint.py", self.dir]), 0)
        check.assert_called_once_with(self.dir, "DemoAssertions")

    def test_a_repository_without_a_package_exits_one(self):
        _write(self.dir, "CHANGELOG.md", VALID)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fl.main(["family_lint.py", self.dir])
        self.assertEqual((code, out.getvalue()), (1, f"FAIL (1 issue(s)):\n  - {fl.family_sync.NO_PACKAGE}\n"))

    def test_other_inputs_in_the_release_exit_one(self):
        _write(self.dir, ".github/workflows/ci.yml", CI)
        _write(self.dir, ".github/workflows/release.yml", RELEASE.replace("enforce", "report"))
        self.assertEqual(fl.main(["family_lint.py", self.dir]), 1)

    def test_another_version_in_a_project_exits_one(self):
        for name, version in (("P1", "1.1.0"), ("P2", "1.0.0")):
            _write(self.dir, f"src/{name}/{name}.csproj", f"<Project><PropertyGroup><Version>{version}</Version></PropertyGroup></Project>")
        self.assertEqual(fl.main(["family_lint.py", self.dir]), 1)

    def test_violation_exits_one(self):
        _write(self.dir, "CHANGELOG.md", VALID)
        _write(self.dir, "README.md", "The colour of the output.")
        self.assertEqual(fl.main(["family_lint.py", self.dir]), 1)

    def test_template_drift_reported_with_the_fix(self):
        _write(self.dir, "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj", ADAPTER_CSPROJ)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fl.main(["family_lint.py", self.dir])
        self.assertEqual(code, 1)
        self.assertIn("LICENSE: missing (family template)", out.getvalue())
        self.assertIn("\nUpdate the shared files with: python3 .assertions-ci/scripts/family_sync.py --write",
                      out.getvalue())
        listed = out.getvalue().count("\n  - ")
        self.assertIn(f"FAIL ({listed} issue(s)):", out.getvalue())

    def test_no_drift_adds_no_drift_lines(self):
        _write(self.dir, "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj", ADAPTER_CSPROJ)
        out = io.StringIO()
        with mock.patch.object(fl.family_sync, "check", return_value=[]), contextlib.redirect_stdout(out):
            fl.main(["family_lint.py", self.dir])
        self.assertNotIn("family_sync.py --write", out.getvalue())

    def test_readme_facts_run_when_an_adapter_exists(self):
        _write(self.dir, "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj", ADAPTER_CSPROJ)
        _write(self.dir, "src/GrpcAssertions.TUnit/README.md", "no family list")
        self.assertEqual(fl.main(["family_lint.py", self.dir]), 1)



class CoverageEdgeTests(_Base):
    def test_breaking_section_is_allowed_anywhere(self):
        text = VALID.replace("### Added\n- `Thing.New()`", "### BREAKING\n- old API removed.\n### Added\n- `Thing.New()`")
        self.assertEqual(self.changelog(text), [])

    @unittest.skipUnless(shutil.which("git"), "git not available")
    def test_tracked_files_in_a_git_checkout(self):
        _write(self.dir, "tracked.md", "x")
        _write(self.dir, "untracked.md", "x")
        subprocess.run(["git", "init", "-q", self.dir], check=True)
        subprocess.run(["git", "-C", self.dir, "add", "tracked.md"], check=True)
        self.assertEqual(fl._tracked_files(self.dir), ["tracked.md"])

    def test_missing_adapter_readme_reported_once(self):
        _write(self.dir, "src/GrpcAssertions.TUnit/GrpcAssertions.TUnit.csproj", ADAPTER_CSPROJ)
        _write(self.dir, "Directory.Packages.props", PROPS)
        _write(self.dir, "README.md", "TUnit 1.83.0 or later")
        self.assertEqual(fl.lint_readme_facts(self.dir, "GrpcAssertions"),
                         ["src/GrpcAssertions.TUnit/README.md: missing"])

    def test_runs_as_a_program(self):
        with mock.patch.object(sys, "argv", ["family_lint.py", self.dir]), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as raised:
            runpy.run_path(fl.__file__, run_name="__main__")
        self.assertEqual(raised.exception.code, 1)   # a folder without a package

if __name__ == "__main__":
    unittest.main(verbosity=2)
