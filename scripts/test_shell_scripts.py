"""Unit tests for the shell scripts of package-ci.yml, run with bash against a stand-in dotnet (Git Bash on Windows).

Run with: python -m unittest discover -s scripts -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.abspath(__file__))

# The bash on PATH, by its full path: on Windows a bare "bash" would start the one in the system folder first (WSL),
# not Git Bash. Outside CI the tests skip without a usable bash; in CI (CI=true) they never skip, so a runner without
# one fails instead of passing with nothing tested.
BASH = shutil.which("bash")
USABLE_BASH = BASH is not None and (sys.platform != "win32" or "\\git\\" in BASH.lower())
NEEDS_BASH = unittest.skipUnless(USABLE_BASH or os.environ.get("CI") == "true", "needs bash: Git Bash on Windows")

# A stand-in for dotnet: --version prints the SDK version, and fails without one; msbuild <project> -getProperty:<name> prints the value
# that the test wrote to <project>.<name>, with a carriage return when CRLF is set (as on Windows), and fails for a
# project whose .fail file exists; run writes its arguments to the file runs, reads its input as a test project can, and
# fails for a project whose .<framework>.fail file exists.
DOTNET = """#!/usr/bin/env bash
if [ "$1" = --version ]; then [ -n "$SDK_VERSION" ] || exit 1; printf '%s%s\\n' "$SDK_VERSION" "${CRLF:+$'\\r'}"; exit 0; fi
if [ "$1" = run ]; then
  echo "$*" >> runs
  cat > /dev/null
  if [ -e "$3.$5.fail" ]; then echo "a test failed"; exit 2; fi
  exit 0
fi
if [ -e "$2.fail" ]; then echo "MSB1009: Project file does not exist."; exit 1; fi
VALUE=$(cat "$2.${3#-getProperty:}" 2>/dev/null || true)
printf '%s%s\\n' "$VALUE" "${CRLF:+$'\\r'}"
"""


class ShellScriptTests(unittest.TestCase):
    """The folder a script runs in, with the stand-in dotnet."""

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

    def write(self, path, text=""):
        path = os.path.join(self.folder, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)

    def read(self, path):
        path = os.path.join(self.folder, path)
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as file:
            return file.read()

    def run_bash(self, script, *arguments, **variables):
        """Runs a script with the variables, a None left unset; returns the result and what it wrote to GITHUB_OUTPUT."""
        names = ("PACKAGE", "HAS_CORE", "ADAPTERS", "TEST_FRAMEWORKS", "SUITES", "SNAPSHOT", "SMOKE", "PROJECTS", "CRLF")
        env = {name: value for name, value in os.environ.items() if name not in names}
        env.update(PATH=self.path, GITHUB_OUTPUT=os.path.join(self.folder, "output"))
        env.update({name: value for name, value in variables.items() if value is not None})
        result = subprocess.run([BASH, os.path.join(SCRIPTS, script), *arguments], cwd=self.folder, env=env, input="",
                                capture_output=True, text=True, check=False)
        return result, self.read("output")


@NEEDS_BASH
class PackageLayoutTests(ShellScriptTests):
    def layout(self, package="LogAssertions", has_core="true", adapters="TUnit", test_frameworks=None):
        return self.run_bash("package_layout.sh", PACKAGE=package, HAS_CORE=has_core, ADAPTERS=adapters,
                             TEST_FRAMEWORKS=test_frameworks)

    def max_packages(self):
        with open(os.path.join(SCRIPTS, "package_layout.sh"), encoding="utf-8") as script:
            return next(int(line.partition("=")[2]) for line in script if line.startswith("MAX_PACKAGES="))

    def assert_fails(self, message, **inputs):
        result, written = self.layout(**inputs)
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("::error::" + message, result.stdout)
        self.assertEqual("", written)

    def test_a_core_and_the_tunit_adapter(self):
        result, written = self.layout()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "packages=LogAssertions LogAssertions.TUnit\npackage-1=LogAssertions\npackage-2=LogAssertions.TUnit\n"
            "tunit=true\nsuites=LogAssertions.Tests LogAssertions.TUnit.Tests\n"
            "snapshot=LogAssertions.TUnit.SnapshotTests\nsmoke=LogAssertions.TUnit.SmokeTest\n",
            written)

    def test_only_the_tunit_adapter(self):
        result, written = self.layout(package="JsonAssertions", has_core="false")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "packages=JsonAssertions.TUnit\npackage-1=JsonAssertions.TUnit\ntunit=true\nsuites=JsonAssertions.TUnit.Tests\n"
            "snapshot=JsonAssertions.TUnit.SnapshotTests\nsmoke=JsonAssertions.TUnit.SmokeTest\n",
            written)

    def test_adapters_without_tunit(self):
        result, written = self.layout(package="CoreAssertions", adapters="MSTest Xunit\nXunit.Aot\n")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "packages=CoreAssertions CoreAssertions.MSTest CoreAssertions.Xunit CoreAssertions.Xunit.Aot\n"
            "package-1=CoreAssertions\npackage-2=CoreAssertions.MSTest\npackage-3=CoreAssertions.Xunit\n"
            "package-4=CoreAssertions.Xunit.Aot\ntunit=false\n"
            "suites=CoreAssertions.Tests CoreAssertions.MSTest.Tests CoreAssertions.Xunit.Tests CoreAssertions.Xunit.Aot.Tests\n"
            "snapshot=CoreAssertions.SnapshotTests\n"
            "smoke=CoreAssertions.MSTest.SmokeTest CoreAssertions.Xunit.SmokeTest CoreAssertions.Xunit.Aot.SmokeTest\n",
            written)

    def test_test_frameworks_have_tests_and_no_package(self):
        result, written = self.layout(package="SnapshotAssertions", test_frameworks="MSTest NUnit")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "packages=SnapshotAssertions SnapshotAssertions.TUnit\npackage-1=SnapshotAssertions\n"
            "package-2=SnapshotAssertions.TUnit\ntunit=true\n"
            "suites=SnapshotAssertions.Tests SnapshotAssertions.TUnit.Tests SnapshotAssertions.MSTest.Tests "
            "SnapshotAssertions.NUnit.Tests\nsnapshot=SnapshotAssertions.TUnit.SnapshotTests\n"
            "smoke=SnapshotAssertions.TUnit.SmokeTest SnapshotAssertions.MSTest.SmokeTest SnapshotAssertions.NUnit.SmokeTest\n",
            written)

    def test_a_core_without_a_test_framework_fails(self):
        self.assert_fails("Inputs 'adapters' and 'test-frameworks' are both empty: the smoke test of the packages needs a test "
                          "framework", adapters=" ", test_frameworks="\n")

    def test_the_publish_action_takes_a_core_without_adapters(self):
        """package-publish does not take test-frameworks: it runs no tests."""
        result, written = self.layout(adapters="")

        self.assertEqual(0, result.returncode, result.stdout)
        self.assertIn("packages=LogAssertions\npackage-1=LogAssertions\n", written)

    def test_a_core_without_adapters(self):
        result, written = self.layout(adapters="", test_frameworks="NUnit")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("packages=LogAssertions\n", written)
        self.assertIn("suites=LogAssertions.Tests LogAssertions.NUnit.Tests\nsnapshot=LogAssertions.SnapshotTests\n", written)

    def test_a_package_that_is_no_name_fails(self):
        for package in ("", "logAssertions", "LogAssertions.TUnit", "../LogAssertions"):
            with self.subTest(package):
                self.assert_fails(f"Input 'package' must be a package name such as LogAssertions, got '{package}'",
                                  package=package)

    def test_a_core_that_is_no_boolean_fails(self):
        self.assert_fails("Input 'has-core' must be 'true' or 'false', got 'yes'", has_core="yes")

    def test_a_framework_that_is_no_name_fails(self):
        for name in ("tunit", "TUnit,NUnit", "../TUnit", "Xunit.", "*"):
            with self.subTest(name):
                self.assert_fails("Inputs 'adapters' and 'test-frameworks' take names such as TUnit or Xunit.Aot with spaces "
                                  f"between them, got '{name}'", adapters=name)

    def test_a_framework_named_twice_fails(self):
        self.assert_fails("Inputs 'adapters' and 'test-frameworks' name TUnit more than once", test_frameworks="NUnit TUnit")

    def test_no_package_fails(self):
        self.assert_fails("Without a core and without adapters there is no package", has_core="false", adapters=" ")

    def test_test_frameworks_without_a_core_fail(self):
        self.assert_fails("Input 'test-frameworks' needs a core", has_core="false", test_frameworks="NUnit")

    def test_more_packages_than_the_publish_action_has_steps_for_fail(self):
        most = self.max_packages()
        names = [f"A{number}" for number in range(1, most)]
        result, _ = self.layout(adapters=" ".join(names))
        self.assertEqual(0, result.returncode, result.stdout)
        os.remove(os.path.join(self.folder, "output"))

        self.assert_fails(f"{most + 1} packages, and package-publish has the steps for {most}", adapters=" ".join([*names, "More"]))

    def test_the_publish_action_has_a_step_for_each_package(self):
        with open(os.path.join(SCRIPTS, "..", ".github", "actions", "package-publish", "action.yml"), encoding="utf-8") as file:
            action = file.read()
        steps = action.split("\n    - name: ")
        for number in range(1, self.max_packages() + 1):
            package = "${{ steps.layout.outputs.package-%d }}.${{ inputs.version }}" % number
            found = [step for step in steps if f"/{package}.nupkg\n" in step]
            self.assertEqual(1, len(found), number)
            self.assertIn(f"/{package}.cdx.json\n", found[0])
            self.assertEqual(3 if number > 1 else 2, found[0].count("steps.layout.outputs.package-"), number)
            # Every repository has a first package, and a step for any other one runs only when there is such a package.
            self.assertEqual(number > 1, f"\n      if: steps.layout.outputs.package-{number} != ''\n" in found[0], number)
        self.assertNotIn(f"outputs.package-{self.max_packages() + 1}", action)

    def test_without_adapters_set_fails(self):
        result, _ = self.layout(adapters=None)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("ADAPTERS", result.stderr)


@NEEDS_BASH
class TargetFrameworksTests(ShellScriptTests):
    SUITES = ("LogAssertions.Tests", "LogAssertions.TUnit.Tests")
    SNAPSHOT = "LogAssertions.TUnit.SnapshotTests"
    SMOKE = "LogAssertions.TUnit.SmokeTest"

    def project(self, name, frameworks=None, framework=None):
        project = f"tests/{name}/{name}.csproj"
        for prop, value in (("TargetFrameworks", frameworks), ("TargetFramework", framework)):
            if value is not None:
                self.write(f"{project}.{prop}", value)
        return project

    def projects(self, frameworks="net10.0;net11.0", framework=None):
        for name in (*self.SUITES, self.SNAPSHOT, self.SMOKE):
            self.project(name, frameworks, framework)

    def run_script(self, sdk="11.0.101", crlf=False, suites=" ".join(SUITES)):
        return self.run_bash("target_frameworks.sh", SUITES=suites, SNAPSHOT=self.SNAPSHOT, SMOKE=self.SMOKE,
                             SDK_VERSION=sdk, CRLF="1" if crlf else None)

    def test_writes_each_projects_frameworks_and_the_other_runtimes(self):
        self.projects()
        self.project("LogAssertions.TUnit.Tests", "net11.0")

        result, written = self.run_script()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "suites<<PROJECTS\nLogAssertions.Tests net10.0 net11.0\nLogAssertions.TUnit.Tests net11.0\nPROJECTS\n"
            "snapshot<<PROJECTS\nLogAssertions.TUnit.SnapshotTests net10.0 net11.0\nPROJECTS\n"
            "smoke<<PROJECTS\nLogAssertions.TUnit.SmokeTest net10.0 net11.0\nPROJECTS\n"
            "runtimes<<RUNTIMES\n10.0.x\nRUNTIMES\n",
            written)
        self.assertIn("LogAssertions.Tests net10.0 net11.0\n", result.stdout)
        self.assertIn("SDK 11.0.101; other runtimes: 10.0", result.stdout)

    def test_reads_carriage_returns_as_on_windows(self):
        self.projects()

        result, written = self.run_script(crlf=True)

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("LogAssertions.TUnit.Tests net10.0 net11.0\nPROJECTS\n", written)
        self.assertIn("runtimes<<RUNTIMES\n10.0.x\nRUNTIMES\n", written)
        self.assertIn("SDK 11.0.101; other runtimes: 10.0", result.stdout)

    def test_reads_only_the_given_projects(self):
        self.projects()
        self.write("tests/LogAssertions.Tests/LogAssertions.Tests.csproj.fail")

        result, written = self.run_script(suites="LogAssertions.TUnit.Tests")

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("suites<<PROJECTS\nLogAssertions.TUnit.Tests net10.0 net11.0\nPROJECTS\n", written)

    def test_one_framework_of_the_sdk_needs_no_other_runtime(self):
        self.projects(frameworks="", framework="net11.0")

        result, written = self.run_script()

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("LogAssertions.Tests net11.0\n", written)
        self.assertIn("runtimes<<RUNTIMES\nRUNTIMES\n", written)
        self.assertIn("other runtimes: none", result.stdout)

    def test_one_framework_is_read_with_carriage_returns_as_on_windows(self):
        self.projects(frameworks="", framework="net10.0")

        result, written = self.run_script(crlf=True)

        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("LogAssertions.Tests net10.0\n", written)
        self.assertIn("runtimes<<RUNTIMES\n10.0.x\nRUNTIMES\n", written)

    def test_without_suites_set_fails(self):
        self.projects()

        result, _ = self.run_script(suites=None)

        self.assertNotEqual(0, result.returncode)
        self.assertIn("SUITES", result.stderr)

    def test_a_project_without_a_framework_fails(self):
        self.projects()
        self.project("LogAssertions.TUnit.Tests", frameworks="")

        result, _ = self.run_script()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("LogAssertions.TUnit.Tests.csproj declares no target framework", result.stderr)

    def test_a_project_that_cannot_be_read_fails(self):
        self.projects()
        self.write(self.project("LogAssertions.TUnit.SnapshotTests") + ".fail")

        result, _ = self.run_script()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Could not read the target frameworks of tests/LogAssertions.TUnit.SnapshotTests", result.stderr)

    def test_an_sdk_that_does_not_run_fails(self):
        self.projects()

        result, written = self.run_script(sdk="")

        self.assertNotEqual(0, result.returncode)
        self.assertNotIn("runtimes", written)

    def test_an_unsupported_framework_fails(self):
        self.projects(frameworks="net10.0;netstandard2.0")

        result, _ = self.run_script()

        self.assertNotEqual(0, result.returncode)
        self.assertIn("Unsupported target framework 'netstandard2.0'", result.stdout)


@NEEDS_BASH
class RunSuitesTests(ShellScriptTests):
    PROJECTS = "LogAssertions.Tests net10.0 net11.0\nLogAssertions.TUnit.Tests net11.0"

    @staticmethod
    def run_of(project, framework, arguments=""):
        return (f"run --project tests/{project}/{project}.csproj --framework {framework} --configuration Release "
                f"--no-build{arguments}\n")

    def test_runs_every_project_on_each_of_its_frameworks(self):
        result, _ = self.run_bash("run_suites.sh", PROJECTS=self.PROJECTS)

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(self.run_of("LogAssertions.Tests", "net10.0") + self.run_of("LogAssertions.Tests", "net11.0")
                         + self.run_of("LogAssertions.TUnit.Tests", "net11.0"), self.read("runs"))
        self.assertIn("::group::LogAssertions.TUnit.Tests on net11.0\n::endgroup::\n", result.stdout)

    def test_passes_its_arguments_on(self):
        result, _ = self.run_bash("run_suites.sh", "-p:A=1", "--", "--coverage", PROJECTS="LogAssertions.Tests net11.0\n")

        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(self.run_of("LogAssertions.Tests", "net11.0", " -p:A=1 -- --coverage"), self.read("runs"))

    def test_a_failure_does_not_stop_the_others(self):
        self.write("tests/LogAssertions.Tests/LogAssertions.Tests.csproj.net10.0.fail")
        self.write("tests/LogAssertions.TUnit.Tests/LogAssertions.TUnit.Tests.csproj.net11.0.fail")

        result, _ = self.run_bash("run_suites.sh", PROJECTS=self.PROJECTS)

        self.assertEqual(1, result.returncode, result.stderr)
        self.assertEqual(3, len(self.read("runs").splitlines()))
        self.assertIn("::error::Failed: LogAssertions.Tests on net10.0, LogAssertions.TUnit.Tests on net11.0\n",
                      result.stdout)

    def test_nothing_to_run_fails(self):
        result, _ = self.run_bash("run_suites.sh", PROJECTS="")

        self.assertEqual(1, result.returncode, result.stderr)
        self.assertIn("::error::No test project to run", result.stdout)


if __name__ == "__main__":
    unittest.main()
