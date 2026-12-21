"""Unit tests for target_frameworks.sh, run with bash against a stand-in dotnet (Git Bash on Windows).

Run with: python -m unittest discover -s scripts -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "target_frameworks.sh")

# The bash on PATH, by its full path: on Windows a bare "bash" would start the one in the system folder first (WSL),
# not Git Bash. Outside CI the tests skip without a usable bash; in CI (CI=true) they never skip, so a runner without
# one fails instead of passing with nothing tested.
BASH = shutil.which("bash")
USABLE_BASH = BASH is not None and (sys.platform != "win32" or "\\git\\" in BASH.lower())

# A stand-in for dotnet: --version prints the SDK version; msbuild <project> -getProperty:<name> prints the value
# that the test wrote to <project>.<name>, with a carriage return when CRLF is set (as on Windows), and fails for a
# project whose .fail file exists.
DOTNET = """#!/usr/bin/env bash
if [ "$1" = --version ]; then printf '%s%s\\n' "$SDK_VERSION" "${CRLF:+$'\\r'}"; exit 0; fi
if [ -e "$2.fail" ]; then echo "MSB1009: Project file does not exist."; exit 1; fi
VALUE=$(cat "$2.${3#-getProperty:}" 2>/dev/null || true)
printf '%s%s\\n' "$VALUE" "${CRLF:+$'\\r'}"
"""


@unittest.skipUnless(USABLE_BASH or os.environ.get("CI") == "true", "needs bash: Git Bash on Windows")
class TargetFrameworksTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        bin_folder = os.path.join(self.folder, "bin")
        os.mkdir(bin_folder)
        dotnet = os.path.join(bin_folder, "dotnet")
        with open(dotnet, "w", encoding="utf-8", newline="\n") as stub:
            stub.write(DOTNET)
        os.chmod(dotnet, 0o755)
        self.path = bin_folder + os.pathsep + os.environ.get("PATH", "")

    def project(self, name, frameworks=None, framework=None):
        folder = os.path.join(self.folder, "tests", name)
        os.makedirs(folder, exist_ok=True)
        project = os.path.join("tests", name, name + ".csproj")
        for prop, value in (("TargetFrameworks", frameworks), ("TargetFramework", framework)):
            if value is not None:
                with open(os.path.join(self.folder, project + "." + prop), "w", encoding="utf-8") as file:
                    file.write(value)
        return project

    def projects(self, frameworks="net10.0;net11.0", core=True):
        if core:
            self.project("LogAssertions.Tests", frameworks)
        self.project("LogAssertions.TUnit.Tests", frameworks)
        self.project("LogAssertions.TUnit.SnapshotTests", frameworks)
        self.project("LogAssertions.TUnit.SmokeTest", frameworks)

    def run_script(self, has_core="true", sdk="11.0.101", crlf=False):
        output = os.path.join(self.folder, "output")
        env = dict(os.environ, PATH=self.path, PACKAGE="LogAssertions", GITHUB_OUTPUT=output, SDK_VERSION=sdk)
        env.pop("HAS_CORE", None)
        if has_core is not None:
            env["HAS_CORE"] = has_core
        if crlf:
            env["CRLF"] = "1"
        result = subprocess.run([BASH, SCRIPT], cwd=self.folder, env=env, capture_output=True, text=True, check=False)
        written = ""
        if os.path.exists(output):
            with open(output, encoding="utf-8") as file:
                written = file.read()
        return result, written

    def test_writes_each_projects_frameworks_and_the_other_runtimes(self):
        self.projects()

        result, written = self.run_script()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "core=net10.0 net11.0\nadapter=net10.0 net11.0\nsnapshot=net10.0 net11.0\nsmoke=net10.0 net11.0\n"
            "runtimes<<RUNTIMES\n10.0.x\nRUNTIMES\n",
            written)
        self.assertIn("SDK 11.0.101; core: net10.0 net11.0", result.stdout)

    def test_reads_carriage_returns_as_on_windows(self):
        self.projects()

        result, written = self.run_script(crlf=True)

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("adapter=net10.0 net11.0\n", written)
        self.assertIn("runtimes<<RUNTIMES\n10.0.x\nRUNTIMES\n", written)

    def test_without_core_reads_no_core_project(self):
        self.projects(core=False)

        result, written = self.run_script(has_core="false")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("core=\n", written)
        self.assertIn("core: none", result.stdout)

    def test_one_framework_of_the_sdk_needs_no_other_runtime(self):
        self.projects(frameworks="")
        for name in ("Tests", "TUnit.Tests", "TUnit.SnapshotTests", "TUnit.SmokeTest"):
            self.project("LogAssertions." + name, framework="net11.0")

        result, written = self.run_script()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("core=net11.0\n", written)
        self.assertIn("runtimes<<RUNTIMES\nRUNTIMES\n", written)
        self.assertIn("other runtimes: none", result.stdout)

    def test_one_framework_is_read_with_carriage_returns_as_on_windows(self):
        self.projects(frameworks="")
        for name in ("Tests", "TUnit.Tests", "TUnit.SnapshotTests", "TUnit.SmokeTest"):
            self.project("LogAssertions." + name, framework="net10.0")

        result, written = self.run_script(crlf=True)

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("core=net10.0\n", written)
        self.assertIn("runtimes<<RUNTIMES\n10.0.x\nRUNTIMES\n", written)

    def test_without_has_core_fails(self):
        self.projects()

        result, _ = self.run_script(has_core=None)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("HAS_CORE", result.stderr)

    def test_a_project_without_a_framework_fails(self):
        self.projects()
        self.project("LogAssertions.TUnit.Tests", frameworks="")

        result, _ = self.run_script()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("LogAssertions.TUnit.Tests.csproj declares no target framework", result.stderr)

    def test_a_project_that_cannot_be_read_fails(self):
        self.projects()
        project = self.project("LogAssertions.TUnit.SnapshotTests")
        open(os.path.join(self.folder, project + ".fail"), "w", encoding="utf-8").close()

        result, _ = self.run_script()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Could not read the target frameworks of tests/LogAssertions.TUnit.SnapshotTests", result.stderr)

    def test_an_unsupported_framework_fails(self):
        self.projects(frameworks="net10.0;netstandard2.0")

        result, _ = self.run_script()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Unsupported target framework 'netstandard2.0'", result.stdout)


if __name__ == "__main__":
    unittest.main()
