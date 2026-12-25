"""Unit tests for nuget_validation.py. Run with: python -m unittest discover -s scripts -v"""

import contextlib
import io
import json
import runpy
import sys
import unittest
from unittest import mock

import nuget_validation as nv

VALID = {"IsValid": True, "Packages": {"/a/artifacts/A.1.0.0.nupkg": {"Errors": [], "IsValid": True}}}


def _error(code, message, file_name=None, help_text=None):
    return {"ErrorCode": code, "Message": message, "HelpText": help_text, "FileName": file_name}


class ReportTests(unittest.TestCase):
    def test_valid_packages(self):
        self.assertEqual(nv.report(VALID), (["OK    A.1.0.0.nupkg"], True))

    def test_errors_grouped_by_rule_with_examples(self):
        errors = [_error(112, f"path {i}", "lib/net10.0/A.dll") for i in range(5)] + [_error(32, "no icon")]
        result = {"IsValid": False, "Packages": {"C:\\out\\A.1.0.0.nupkg": {"Errors": errors, "IsValid": False}}}
        lines, valid = nv.report(result)
        self.assertFalse(valid)
        self.assertEqual(lines[0], "FAIL  A.1.0.0.nupkg (6 error(s))")
        self.assertEqual(lines[1], "::error::A.1.0.0.nupkg: rule 112, 5x: path 0 [lib/net10.0/A.dll]; "
                                   "path 1 [lib/net10.0/A.dll]; path 2 [lib/net10.0/A.dll] (and 2 more)")
        self.assertEqual(lines[2], "::error::A.1.0.0.nupkg: rule 32, 1x: no icon")

    def test_help_text_shown(self):
        result = {"IsValid": False, "Packages": {"A.nupkg": {"Errors": [_error(7, "bad", help_text="see docs")]}}}
        self.assertIn("rule 7, 1x: bad (see docs)", nv.report(result)[0][1])

    def test_invalid_flag_without_errors_is_invalid(self):
        result = {"IsValid": False, "Packages": {"A.nupkg": {"Errors": [], "IsValid": True}}}
        self.assertFalse(nv.report(result)[1])


def _packages(*errors):
    return {"IsValid": not errors, "Packages": {"A.nupkg": {"Errors": list(errors), "IsValid": not errors}}}


UNAVAILABLE = _error(119, "Source file 'https://example.test/A.cs' is not accessible (HTTP status code = 503)", "lib/A.dll")
MISSING = _error(119, "Source file 'https://example.test/A.cs' is not accessible (HTTP status code = 404)", "lib/A.dll")


class TemporaryTests(unittest.TestCase):
    def test_an_address_without_an_answer_is_temporary(self):
        for error in (
            UNAVAILABLE,
            _error(119, "Source file 'https://example.test/A.cs' is not accessible (HTTP status code = 429)"),
            _error(119, "Source file 'https://example.test/A.cs' is not accessible: The connection was\nclosed. (HTTP status code = 404)"),
            _error(52, "Project url 'https://example.test/' is not accessible"),
            _error(52, "Repository url 'https://example.test/' is not accessible"),
        ):
            with self.subTest(message=error["Message"]):
                self.assertTrue(nv.is_temporary(error))

    def test_any_other_error_is_not(self):
        for error in (
            MISSING,
            _error(119, "Source file 'nowhere' is not a valid uri"),
            _error(52, "Project url 'nowhere' is not valid"),
            _error(113, "Source file '/src/A.cs' is not accessible"),
            _error(120, "Source file 'https://example.test/A.cs' hash differ from the expected hash"),
            {"ErrorCode": 119},
        ):
            with self.subTest(error=error):
                self.assertFalse(nv.is_temporary(error))

    def test_errors_count_only_when_all_are_temporary(self):
        self.assertEqual(nv.temporary_errors(_packages(UNAVAILABLE, UNAVAILABLE)), [UNAVAILABLE, UNAVAILABLE])
        self.assertEqual(nv.temporary_errors(_packages(UNAVAILABLE, MISSING)), [])
        self.assertEqual(nv.temporary_errors(VALID), [])


class MainTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(nv.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, *runs):
        """Runs main with a tool that gives these outputs, each a text or a result, one per run, with its exit code."""
        outputs = [mock.Mock(returncode=status, stdout=(raw if isinstance(raw, str) else json.dumps(raw)).encode())
                   for raw, status in runs]
        out = io.StringIO()
        with mock.patch.object(nv.subprocess, "run", side_effect=outputs) as self.tool, contextlib.redirect_stdout(out):
            code = nv.main(["nuget_validation.py", "tool", "A.nupkg"])
        self.assertEqual(self.tool.call_count, len(runs))
        return code, out.getvalue()

    def test_valid_output_with_a_byte_order_mark(self):
        self.assertEqual(self.run_main(("\ufeff" + json.dumps(VALID), 0)), (0, "OK    A.1.0.0.nupkg\n"))
        self.assertEqual(self.tool.call_args.args[0], ["tool", "A.nupkg"])

    def test_invalid_output_exits_one(self):
        code, out = self.run_main((_packages(_error(32, "no icon")), 1))
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["FAIL  A.nupkg (1 error(s))", "::error::A.nupkg: rule 32, 1x: no icon"])

    def test_invalid_output_of_a_tool_that_exits_zero_exits_one(self):
        self.assertEqual(self.run_main((_packages(_error(32, "no icon")), 0))[0], 1)

    def test_a_temporary_error_is_tried_again(self):
        code, out = self.run_main((_packages(UNAVAILABLE, UNAVAILABLE), 1), (_packages(UNAVAILABLE), 1), (VALID, 0))
        self.assertEqual(code, 0)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [15, 30])
        self.assertEqual(out.splitlines(), [
            "2 address(es) could not be read, such as: Source file 'https://example.test/A.cs' is not accessible "
            "(HTTP status code = 503). Trying again in 15 s",
            "1 address(es) could not be read, such as: Source file 'https://example.test/A.cs' is not accessible "
            "(HTTP status code = 503). Trying again in 30 s",
            "OK    A.1.0.0.nupkg",
        ])

    def test_a_temporary_error_that_stays_exits_one(self):
        code, out = self.run_main(*[(_packages(UNAVAILABLE), 1)] * 4)
        self.assertEqual(code, 1)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [15, 30, 60])
        self.assertIn("::error::A.nupkg: rule 119, 1x: Source file 'https://example.test/A.cs'", out)
        self.assertIn("::error::The addresses above still gave no answer. ", out)

    def test_a_page_that_cannot_be_read_can_be_a_wrong_address(self):
        page = _error(52, "Project URL 'https://example.test/wrong' is not accessible")
        for errors in ((page,), (UNAVAILABLE, page)):
            with self.subTest(errors=len(errors)):
                code, out = self.run_main(*[(_packages(*errors), 1)] * 4)
                self.assertEqual(code, 1)
                self.assertIn("::error::An address above still could not be read. Check that the project and repository "
                              "addresses of the packages are right. ", out)
                self.assertNotIn("says nothing about the packages", out)

    def test_no_new_run_starts_after_the_limit(self):
        for seconds, runs in ((284, 2), (286, 1)):
            with self.subTest(seconds=seconds), mock.patch.object(nv.time, "monotonic", side_effect=[0, seconds, 999]):
                code, out = self.run_main(*[(_packages(UNAVAILABLE), 1)] * runs)
                self.assertEqual(code, 1)
                self.assertIn("::error::The addresses above still gave no answer. ", out)

    def test_another_error_beside_it_is_not_tried_again(self):
        code, out = self.run_main((_packages(UNAVAILABLE, MISSING), 1))
        self.assertEqual(code, 1)
        self.assertNotIn("still gave no answer", out)

    def test_another_error_after_a_temporary_one_ends_the_tries(self):
        self.assertEqual(self.run_main((_packages(UNAVAILABLE), 1), (_packages(MISSING), 1))[0], 1)

    def test_a_tool_that_fails_with_valid_packages_exits_one(self):
        code, out = self.run_main((VALID, 3))
        self.assertEqual(code, 1)
        self.assertIn("::error::The NuGet package validation exited with 3", out)

    def test_text_that_is_not_json_exits_one(self):
        for runs in ([("Unhandled exception", 134)], [(_packages(UNAVAILABLE), 1), ("Unhandled exception", 134)]):
            with self.subTest(runs=len(runs)):
                code, out = self.run_main(*runs)
                self.assertEqual(code, 1)
                self.assertIn("::error::The NuGet package validation did not write JSON (exit code 134):\nUnhandled exception", out)

    def test_no_package_exits_one(self):
        code, out = self.run_main(({"IsValid": True, "Packages": {}}, 0))
        self.assertEqual(code, 1)
        self.assertIn("reported no package", out)

    def test_wrong_arguments_print_usage(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(nv.main(["nuget_validation.py", "tool"]), 2)

    def test_runs_as_a_program(self):
        tool = [sys.executable, "-c", f"print({json.dumps(VALID)!r})"]
        with mock.patch.object(sys, "argv", ["nuget_validation.py", *tool]), \
                contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as raised:
            runpy.run_path(nv.__file__, run_name="__main__")
        self.assertEqual(raised.exception.code, 0)
        self.assertEqual(out.getvalue(), "OK    A.1.0.0.nupkg\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
