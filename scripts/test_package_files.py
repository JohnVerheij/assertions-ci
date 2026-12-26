"""Unit tests for package_files.py. Run with: python -m unittest discover -s scripts -v"""

import contextlib
import io
import os
import runpy
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import package_files as pf

CORE = ["A.nuspec", "lib/net10.0/A.dll", "analyzers/dotnet/cs/A.Analyzers.dll"]
ADAPTER = ["A.TUnit.nuspec", "lib/net10.0/A.TUnit.dll", "build/A.TUnit.targets"]


class MissingTests(unittest.TestCase):
    def missing(self, *expected, core=(), adapter=()):
        return pf.missing(list(expected), {"A": CORE + list(core), "A.TUnit": ADAPTER + list(adapter)})

    def test_a_file_in_either_package_is_fine(self):
        self.assertEqual(self.missing("analyzers/dotnet/cs/A.Analyzers.dll", "build/A.TUnit.targets"), [])

    def test_a_file_in_none_of_the_packages_flagged(self):
        self.assertEqual(self.missing("build/A.TUnit.props", "analyzers/dotnet/cs/A.Analyzers"),
                         ["build/A.TUnit.props is in none of the packages",
                          "analyzers/dotnet/cs/A.Analyzers is in none of the packages"])

    def test_a_build_file_in_the_package_of_another_name_flagged(self):
        for path in ("build/A.TUnit.props", "buildTransitive/A.TUnit.targets", "buildMultiTargeting/A.TUnit.props",
                     "buildCrossTargeting/A.TUnit.props", "build/net10.0/A.TUnit.targets"):
            with self.subTest(path=path):
                self.assertEqual(self.missing(path, core=[path]), [f"{path} is in A; NuGet imports it only from A.TUnit"])
                self.assertEqual(self.missing(path, adapter=[path]), [])
                self.assertEqual(self.missing(path, core=[path], adapter=[path]), [])

    def test_a_file_with_another_role_counts_in_either_package(self):
        for path in ("build/Helper.targets", "content/build/A.TUnit.targets", "build/A.TUnit.txt", "buildTools/A.TUnit.targets"):
            with self.subTest(path=path):
                self.assertEqual(self.missing(path, core=[path]), [])


class MainTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)

    def run_main(self, expected, *packages):
        paths = []
        for number, files in enumerate(packages):
            paths.append(os.path.join(self._td.name, f"{number}.nupkg"))
            with zipfile.ZipFile(paths[-1], "w") as package:
                for name in files:
                    package.writestr(name, "x")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {} if expected is None else {"EXPECTED_FILES": expected}), contextlib.redirect_stdout(out):
            code = pf.main(["package_files.py", *paths])
        return code, out.getvalue()

    def test_the_paths_are_read_one_per_line(self):
        self.assertEqual(self.run_main("  build/A.TUnit.targets  \n\nanalyzers/dotnet/cs/A.Analyzers.dll\n", CORE, ADAPTER),
                         (0, "OK  2 expected file(s) in A, A.TUnit\n"))

    def test_a_missing_file_fails_with_the_files_of_each_package(self):
        code, out = self.run_main("build/B.targets", CORE, ADAPTER)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[:3], ["::error::build/B.targets is in none of the packages", "A:", "  A.nuspec"])
        self.assertIn("A.TUnit:\n  A.TUnit.nuspec\n", out)

    def test_without_packages_or_paths_it_says_how_to_use_it(self):
        self.assertEqual(self.run_main("build/A.targets")[0], 2)
        self.assertEqual(self.run_main(" \n", CORE)[0], 2)
        self.assertEqual(self.run_main(None, CORE)[0], 2)

    def test_runs_as_a_script(self):
        with mock.patch.object(sys, "argv", ["package_files.py"]), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as stop:
                runpy.run_path(pf.__file__, run_name="__main__")
        self.assertEqual(stop.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
