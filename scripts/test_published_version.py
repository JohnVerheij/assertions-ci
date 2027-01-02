"""Unit tests for published_version.py. Run with: python -m unittest discover -s scripts -v"""

from __future__ import annotations

import http.client
import io
import os
import runpy
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

import published_version as gate

COMMIT = "c" * 40
OTHER = "d" * 40
CORE = "https://api.nuget.org/v3-flatcontainer/logassertions/1.2.0-rc.1/logassertions.nuspec"
ADAPTER = "https://api.nuget.org/v3-flatcontainer/logassertions.tunit/1.2.0-rc.1/logassertions.tunit.nuspec"


def nuspec(commit: str | None, namespace: str = ' xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"') -> bytes:
    repository = "" if commit is None else f'<repository type="git" url="https://example.com/a" commit="{commit}" />'
    return f"<package{namespace}><metadata><id>A</id>{repository}</metadata></package>".encode()


def run(published: dict[str, bytes], **changes: str | None) -> tuple[int, str]:
    env = {"PACKAGES": "LogAssertions LogAssertions.TUnit", "VERSION": "1.2.0-RC.1", "COMMIT": COMMIT} | changes
    out = io.StringIO()
    with mock.patch.dict(os.environ, {name: value for name, value in env.items() if value is not None}, clear=True), redirect_stdout(out):
        code = gate.main(published.get)
    return code, out.getvalue()


class MainTests(unittest.TestCase):
    def test_a_new_version_passes(self):
        code, text = run({})
        self.assertEqual(code, 0)
        self.assertEqual(text.count("is not on nuget.org yet"), 2)

    def test_a_run_again_after_a_push_passes(self):
        code, text = run({CORE: nuspec(COMMIT), ADAPTER: nuspec(COMMIT.upper(), namespace="")})
        self.assertEqual(code, 0)
        self.assertEqual(text.count("built from this commit"), 2)

    def test_the_output_names_the_packages_of_this_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            for index, (published, expected) in enumerate((
                    ({}, "present=\n"),
                    ({CORE: nuspec(COMMIT)}, "present=LogAssertions\n"),
                    ({ADAPTER: nuspec(COMMIT)}, "present=LogAssertions.TUnit\n"),
                    ({CORE: nuspec(COMMIT), ADAPTER: nuspec(COMMIT)}, "present=LogAssertions LogAssertions.TUnit\n"),
                    ({CORE: nuspec(COMMIT), ADAPTER: nuspec(OTHER)}, ""),
                    ({CORE: b"<package>"}, ""))):
                with self.subTest(expected=expected, published=list(published)):
                    output = os.path.join(folder, str(index))
                    run(published, GITHUB_OUTPUT=output)
                    with open(output, "a+", encoding="utf-8") as handle:
                        handle.seek(0)
                        self.assertEqual(handle.read(), expected)

    def test_a_package_of_another_commit_fails(self):
        for published in ({CORE: nuspec(OTHER)}, {ADAPTER: nuspec(OTHER)}, {CORE: nuspec(COMMIT), ADAPTER: nuspec(OTHER)}):
            with self.subTest(published=list(published)):
                code, text = run(published)
                self.assertEqual(code, 1)
                self.assertEqual(text.count("::error::"), 1)
                self.assertIn(f"built from {OTHER}, and this run builds {COMMIT}", text)

    def test_a_package_without_a_commit_fails(self):
        for commit in (None, " "):
            with self.subTest(commit=commit):
                code, text = run({CORE: nuspec(commit)})
                self.assertEqual(code, 1)
                self.assertIn("built from an unknown commit", text)

    def test_without_core_only_the_adapter_is_read(self):
        code, text = run({CORE: nuspec(OTHER)}, PACKAGES="LogAssertions.TUnit")
        self.assertEqual(code, 0)
        self.assertEqual(text, "LogAssertions.TUnit 1.2.0-RC.1 is not on nuget.org yet\n")

    def test_another_address_of_the_packages(self):
        code, _ = run({"http://localhost/x/logassertions/1.2.0-rc.1/logassertions.nuspec": nuspec(OTHER)}, FLAT_CONTAINER="http://localhost/x/")
        self.assertEqual(code, 1)

    def test_what_cannot_be_read_fails(self):
        code, text = run({CORE: b"<package>"})
        self.assertEqual(code, 1)
        self.assertIn("::error::Could not compare the packages with nuget.org: ", text)
        for error in (OSError("line 1\nline 2"), http.client.IncompleteRead(b"")):
            out = io.StringIO()
            with self.subTest(error=error), mock.patch.dict(os.environ, {"PACKAGES": "A", "VERSION": "1.0.0", "COMMIT": COMMIT}, clear=True), \
                    redirect_stdout(out):
                self.assertEqual(gate.main(mock.Mock(side_effect=error)), 1)
                self.assertEqual(out.getvalue().count("\n"), 1)

    def test_a_wrong_environment_fails(self):
        for changes in ({"PACKAGES": None}, {"PACKAGES": " "}, {"COMMIT": None}, {"COMMIT": ""}, {"COMMIT": "main"}, {"COMMIT": COMMIT[1:]}):
            with self.subTest(changes=changes):
                self.assertEqual(run({}, **changes)[0], 1)

    def test_runs_as_a_script(self):
        env = {"PACKAGES": "LogAssertions LogAssertions.TUnit", "VERSION": "1.2.0-rc.1", "COMMIT": COMMIT}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("http_retry.read", return_value=nuspec(COMMIT)) as read, \
                redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as stop:
            runpy.run_path(gate.__file__, run_name="__main__")
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual([call.args[0].full_url for call in read.call_args_list], [CORE, ADAPTER])


class FetchTests(unittest.TestCase):
    def fetch(self, status: int):
        with mock.patch("http_retry.read", side_effect=urllib.error.HTTPError(CORE, status, "", {}, None)):
            return gate.http_fetch(CORE)

    def test_a_document_that_is_not_there(self):
        self.assertIsNone(self.fetch(404))

    def test_any_other_error_is_raised(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.fetch(403)


if __name__ == "__main__":
    sys.exit(unittest.main())
