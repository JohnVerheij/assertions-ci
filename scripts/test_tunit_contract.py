"""Unit tests for tunit_contract.py. Run with: python -m unittest discover -s scripts -v"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import tunit_contract as gate

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(REPOSITORY, "tests", "TUnitContract", "TUnitContract.csproj")


class TUnitContractTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def write(self, name: str, element: str, packages: dict[str, str]) -> str:
        path = os.path.join(self._dir.name, name)
        items = "".join(f'<{element} Include="{package}" Version="{version}" />' for package, version in packages.items())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"<Project><ItemGroup>{items}</ItemGroup></Project>")
        return path

    def run_gate(self, package: dict[str, str], pinned: dict[str, str]) -> tuple[int, str, str]:
        props = self.write("Directory.Packages.props", "PackageVersion", package)
        project = self.write("TUnitContract.csproj", "PackageReference", pinned)
        output = os.path.join(self._dir.name, "output")
        if os.path.exists(output):
            os.remove(output)
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": output}), redirect_stdout(stdout):
            code = gate.main([props, project])
        written = ""
        if os.path.exists(output):
            with open(output, encoding="utf-8") as handle:
                written = handle.read()
        return code, stdout.getvalue(), written

    def test_runs_on_the_pinned_version_and_on_a_newer_one(self):
        for version in ("1.95.2", "1.95.10", "1.100.0", "2.0.0"):
            with self.subTest(version):
                code, _, written = self.run_gate({"TUnit": version, "TUnit.Core": version}, {"TUnit": "1.95.2"})
                self.assertEqual((0, f"version={version}\nrun=true\n"), (code, written))

    def test_an_older_version_skips_with_a_notice(self):
        code, stdout, written = self.run_gate({"TUnit": "1.95.0"}, {"TUnit": "1.95.2", "TUnit.Mocks": "1.95.2"})
        self.assertEqual((0, "version=1.95.0\nrun=false\n"), (code, written))
        self.assertIn("::notice::The TUnit contract tests need TUnit 1.95.2; this package is on 1.95.0", stdout)

    def test_only_tunit_packages_count(self):
        code, _, written = self.run_gate({"TUnit": "1.96.0", "TUnitExtras": "0.1.0", "Verify.TUnit": "31.0.0"}, {"TUnit": "1.95.2"})
        self.assertEqual((0, "version=1.96.0\nrun=true\n"), (code, written))

    def test_different_or_missing_versions_fail(self):
        for package in ({"TUnit": "1.95.2", "TUnit.Core": "1.95.1"}, {"Verify": "1.0.0"}):
            with self.subTest(package):
                code, stdout, written = self.run_gate(package, {"TUnit": "1.95.2"})
                self.assertEqual((1, ""), (code, written))
                self.assertIn("expected one version for all TUnit packages", stdout)

    def test_a_missing_file_a_version_that_is_none_and_wrong_arguments_fail(self):
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(1, gate.main(["missing.props", CONTRACT]))
            self.assertEqual(1, gate.main([]))
        self.assertIn("::error::usage", stdout.getvalue())
        self.assertEqual(1, self.run_gate({"TUnit": "$(Version)"}, {"TUnit": "1.95.2"})[0])

    def test_the_contract_project_has_one_version(self):
        self.assertRegex(gate.tunit_version(CONTRACT, "PackageReference"), r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
