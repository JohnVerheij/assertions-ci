"""Unit tests for tunit_contract.py. Run with: python -m unittest discover -s scripts -v"""

from __future__ import annotations

import io
import os
import runpy
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from unittest import mock

import tunit_contract as gate

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(REPOSITORY, "tests", "TUnitContract", "TUnitContract.csproj")


class TUnitContractTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def write_nupkg(self, minimums: dict[str, str], frameworks: tuple[str, ...] = ("net10.0", "net11.0")) -> str:
        path = os.path.join(self._dir.name, "Demo.TUnit.1.0.0.nupkg")
        dependencies = "".join(f'<dependency id="{package}" version="{version}" />'
                               for package, version in minimums.items())
        groups = "".join(f'<group targetFramework="{framework}">{dependencies}</group>'
                         for framework in frameworks)
        nuspec = (f'<package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"><metadata><id>Demo.TUnit</id>'
                  f'<version>1.0.0</version><dependencies>{groups}</dependencies></metadata></package>')
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("Demo.TUnit.nuspec", nuspec)
        return path

    def write_contract(self, packages: dict[str, str], minimums: tuple[str, ...] = ("1.95.4",)) -> str:
        path = os.path.join(self._dir.name, "TUnitContract.csproj")
        properties = "".join(f"<TUnitContractMinimum>{value}</TUnitContractMinimum>" for value in minimums)
        items = "".join(f'<PackageReference Include="{package}" Version="{version}" />' for package, version in packages.items())
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"<Project><PropertyGroup>{properties}</PropertyGroup>"
                         f"<ItemGroup>{items}</ItemGroup></Project>")
        return path

    def run_gate(self, nupkg: str, pinned: dict[str, str],
                 minimums: tuple[str, ...] = ("1.95.4",)) -> tuple[int, str, str]:
        project = self.write_contract(pinned, minimums)
        output = os.path.join(self._dir.name, "output")
        if os.path.exists(output):
            os.remove(output)
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": output}), redirect_stdout(stdout):
            code = gate.main([nupkg, project])
        written = ""
        if os.path.exists(output):
            with open(output, encoding="utf-8") as handle:
                written = handle.read()
        return code, stdout.getvalue(), written

    def test_runs_on_the_pinned_version_and_on_a_newer_one(self):
        for version in ("1.95.4", "1.95.10", "1.100.0", "2.0.0"):
            with self.subTest(version):
                nupkg = self.write_nupkg({"TUnit.Assertions": f"[{version}, )", "TUnit.Core": version})
                code, _, written = self.run_gate(nupkg, {"TUnit": "1.95.4"})
                self.assertEqual((0, f"version={version}\nrun=true\n"), (code, written))

    def test_an_older_minimum_skips_with_a_notice(self):
        nupkg = self.write_nupkg({"TUnit.Assertions": "1.95.3", "TUnit.Core": "1.95.3"})
        code, stdout, written = self.run_gate(nupkg, {"TUnit": "1.95.4", "TUnit.Mocks": "1.95.4"})
        self.assertEqual((0, "version=1.95.3\nrun=false\n"), (code, written))
        self.assertIn("::notice::The TUnit contract tests need TUnit 1.95.4; the package requires 1.95.3", stdout)

    def test_the_contract_minimum_decides_not_the_referenced_version(self):
        for version, run in (("1.95.5", "true"), ("1.95.4", "true"), ("1.95.3", "false")):
            with self.subTest(version):
                nupkg = self.write_nupkg({"TUnit.Assertions": version})
                code, stdout, written = self.run_gate(nupkg, {"TUnit": "1.95.9", "TUnit.Mocks": "1.95.9"})
                self.assertEqual((0, f"version={version}\nrun={run}\n"), (code, written))
        self.assertIn("need TUnit 1.95.4; the package requires 1.95.3", stdout)

    def test_a_reference_older_than_the_contract_minimum_fails(self):
        nupkg = self.write_nupkg({"TUnit.Assertions": "1.95.9"})
        code, stdout, written = self.run_gate(nupkg, {"TUnit": "1.95.4"}, ("1.95.9",))
        self.assertEqual((1, ""), (code, written))
        self.assertIn("reference TUnit 1.95.4, older than their TUnitContractMinimum 1.95.9", stdout)

    def test_a_missing_duplicate_or_malformed_contract_minimum_fails(self):
        cases = [(), ("1.95.4", "1.95.4"), ("",), ("1.95",), ("1.95.4-beta",), ("$(TUnitVersion)",)]
        for minimums in cases:
            with self.subTest(minimums):
                nupkg = self.write_nupkg({"TUnit.Assertions": "1.95.4"})
                code, stdout, written = self.run_gate(nupkg, {"TUnit": "1.95.4"}, minimums)
                self.assertEqual((1, ""), (code, written))
                self.assertIn("expected one TUnitContractMinimum with a release version", stdout)

    def test_only_tunit_dependencies_count(self):
        nupkg = self.write_nupkg({"TUnit.Assertions": "1.96.0", "TUnitExtras": "0.1.0", "Verify.TUnit": "31.0.0", "Demo": "1.0.0"})
        code, _, written = self.run_gate(nupkg, {"TUnit": "1.95.4"})
        self.assertEqual((0, "version=1.96.0\nrun=true\n"), (code, written))

    def test_different_or_missing_minimums_fail(self):
        cases = [{"TUnit.Assertions": "1.95.4", "TUnit.Core": "1.95.3"}, {"Demo": "1.0.0"}, {"TUnit.Assertions": ""}]
        for minimums in cases:
            with self.subTest(minimums):
                code, stdout, written = self.run_gate(self.write_nupkg(minimums), {"TUnit": "1.95.4"})
                self.assertEqual((1, ""), (code, written))
                self.assertIn("::error::", stdout)

    def test_a_different_minimum_per_framework_fails(self):
        nupkg = self.write_nupkg({"TUnit.Assertions": "1.95.4"}, ("net10.0",))
        with zipfile.ZipFile(nupkg, "w") as archive:
            archive.writestr("Demo.TUnit.nuspec", '<package><metadata><id>Demo.TUnit</id><version>1.0.0</version><dependencies>'
                             '<group targetFramework="net10.0"><dependency id="TUnit.Core" version="1.95.4" /></group>'
                             '<group targetFramework="net11.0"><dependency id="TUnit.Core" version="1.96.0" /></group>'
                             '</dependencies></metadata></package>')
        self.assertEqual(1, self.run_gate(nupkg, {"TUnit": "1.95.4"})[0])

    def test_a_missing_or_broken_package_and_wrong_arguments_fail(self):
        broken = os.path.join(self._dir.name, "broken.nupkg")
        with open(broken, "w", encoding="utf-8") as handle:
            handle.write("not a zip")
        project = self.write_contract({"TUnit": "1.95.4"})
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(1, gate.main(["missing.nupkg", project]))
            self.assertEqual(1, gate.main([broken, project]))
            self.assertEqual(1, gate.main([]))
        self.assertIn("::error::usage", stdout.getvalue())

    def test_a_package_without_exactly_one_root_nuspec_fails(self):
        for names in ((), ("A.nuspec", "B.nuspec"), ("lib/Demo.nuspec",)):
            with self.subTest(names):
                path = os.path.join(self._dir.name, "Demo.TUnit.1.0.0.nupkg")
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("readme.txt", "")
                    for name in names:
                        archive.writestr(name, "<package />")
                code, stdout, written = self.run_gate(path, {"TUnit": "1.95.4"})
                self.assertEqual((1, ""), (code, written))
                self.assertIn("expected one .nuspec at the root", stdout)

    def test_runs_as_a_program_without_github_output(self):
        nupkg = self.write_nupkg({"TUnit.Assertions": "1.95.4"})
        project = self.write_contract({"TUnit": "1.95.4"})
        environment = {key: value for key, value in os.environ.items() if key != "GITHUB_OUTPUT"}
        with mock.patch.object(sys, "argv", ["tunit_contract.py", nupkg, project]), \
                mock.patch.dict(os.environ, environment, clear=True), redirect_stdout(io.StringIO()) as stdout, \
                self.assertRaises(SystemExit) as raised:
            runpy.run_path(gate.__file__, run_name="__main__")
        self.assertEqual(0, raised.exception.code)
        self.assertIn("The TUnit contract tests run on TUnit 1.95.4.", stdout.getvalue())

    def test_an_exclusive_or_missing_lower_bound_fails(self):
        for declared in ("(1.95.3, )", "(1.95.3,2.0)", "(, 2.0)"):
            with self.subTest(declared):
                code, stdout, written = self.run_gate(self.write_nupkg({"TUnit.Assertions": declared}), {"TUnit": "1.95.4"})
                self.assertEqual((1, ""), (code, written))
                self.assertIn("has no inclusive lower bound", stdout)

    def test_an_inclusive_lower_bound_counts_in_every_form(self):
        nupkg = self.write_nupkg({"TUnit.Assertions": "[1.95.4, )", "TUnit.Core": "1.95.4", "TUnit.Engine": "[1.95.4,2.0)"})
        self.assertEqual((0, "version=1.95.4\nrun=true\n"), self.run_gate(nupkg, {"TUnit": "1.95.4"})[0::2])

    def test_package_ids_compare_without_case(self):
        nupkg = self.write_nupkg({"tunit.assertions": "1.95.4", "TUNIT.Core": "1.95.4"})
        self.assertEqual((0, "version=1.95.4\nrun=true\n"), self.run_gate(nupkg, {"tunit": "1.95.4"})[0::2])

    def test_different_pinned_versions_fail(self):
        nupkg = self.write_nupkg({"TUnit.Assertions": "1.95.4"})
        self.assertEqual(1, self.run_gate(nupkg, {"TUnit": "1.95.4", "TUnit.Mocks": "1.95.3"})[0])

    def test_the_contract_project_has_one_version_not_older_than_its_minimum(self):
        pinned, needed = gate.tunit_version(CONTRACT, "PackageReference"), gate.contract_minimum(CONTRACT)
        self.assertRegex(pinned, r"^\d+\.\d+\.\d+$")
        self.assertGreaterEqual(gate.version_key(pinned), gate.version_key(needed))


if __name__ == "__main__":
    unittest.main()
