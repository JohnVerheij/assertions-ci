"""Unit tests for verify_tag.py. Run with: python -m unittest discover -s scripts -v"""

from __future__ import annotations

import http.client
import io
import os
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import verify_tag as verify

REPO = "owner/LogAssertions.TUnit"
TAG_SHA = "a" * 40
COMMIT = "c" * 40
LIST = f"/repos/{REPO}/rulesets?targets=tag&per_page=100"
KEEP = ("deletion", "non_fast_forward", "update")


def rulesets(*sets: dict) -> dict:
    """The answers of GitHub for the rulesets of the repository, numbered from 1."""
    answers: dict = {LIST: []}
    for number, given in enumerate(sets, start=1):
        values = {"name": f"Rules {number}", "target": "tag", "enforcement": "active", "rules": KEEP,
                  "include": ["refs/tags/v*"], "exclude": [], **given}
        listed = {"id": number, **{key: values[key] for key in ("name", "target", "enforcement")}}
        answers[LIST].append(listed)
        answers[f"/repos/{REPO}/rulesets/{number}"] = {
            **listed, "conditions": {"ref_name": {key: values[key] for key in ("include", "exclude")}},
            "rules": [{"type": rule} for rule in values["rules"]]}
    return answers


def api(*, ref_type="tag", verified=True, reason="valid", object_type="commit", commit=COMMIT,
        default_branch="main", status="behind") -> dict:
    return {
        f"/repos/{REPO}/git/ref/tags/v0.13.0": {"object": {"type": ref_type, "sha": TAG_SHA}},
        f"/repos/{REPO}/git/tags/{TAG_SHA}": {
            "verification": {"verified": verified, "reason": reason},
            "object": {"type": object_type, "sha": commit},
            "tagger": {"name": "Maintainer", "date": "2026-11-02T10:00:00Z"},
        },
        f"/repos/{REPO}": {"default_branch": default_branch},
        f"/repos/{REPO}/compare/{default_branch}...{commit}": {"status": status},
        **rulesets({}),
    }


def fetcher(responses: dict):
    def fetch(path: str) -> dict:
        if path not in responses:
            raise ValueError(f"GitHub API {path} returned HTTP 404")
        return responses[path]

    return fetch


def run_check(responses: dict, *, ref="refs/tags/v0.13.0", sha=COMMIT, expected="0.13.0") -> list[str]:
    return verify.check(REPO, ref, sha, expected, fetcher(responses))[1]


class TagNameTests(unittest.TestCase):
    def test_returns_the_tag(self):
        self.assertEqual(verify.tag_name("refs/tags/v1.2.3", "1.2.3"), "v1.2.3")

    def test_expected_version_is_optional(self):
        self.assertEqual(verify.tag_name("refs/tags/v1.2.3-rc.1", ""), "v1.2.3-rc.1")

    def test_branch_ref_fails(self):
        with self.assertRaisesRegex(ValueError, "must run on a tag"):
            verify.tag_name("refs/heads/main", "")

    def test_tag_without_v_fails(self):
        with self.assertRaisesRegex(ValueError, "start with 'v'"):
            verify.tag_name("refs/tags/1.2.3", "")

    def test_tag_that_differs_from_the_built_version_fails(self):
        with self.assertRaisesRegex(ValueError, "does not match the built version 1.2.4"):
            verify.tag_name("refs/tags/v1.2.3", "1.2.4")


class CheckTests(unittest.TestCase):
    def test_signed_annotated_tag_on_main_passes(self):
        lines = run_check(api())
        self.assertIn("signature verified (valid)", lines[0])
        self.assertIn("is on main", lines[2])
        self.assertEqual(lines[3], "kept as it is by: Rules 1")

    def test_commit_identical_to_the_default_branch_passes(self):
        run_check(api(status="identical"))

    def test_run_sha_equal_to_the_tag_object_is_accepted(self):
        run_check(api(), sha=TAG_SHA)

    def test_lightweight_tag_fails(self):
        with self.assertRaisesRegex(ValueError, "lightweight tag"):
            run_check(api(ref_type="commit"))

    def test_unverified_signature_fails_with_the_reason(self):
        with self.assertRaisesRegex(ValueError, "reason: unsigned"):
            run_check(api(verified=False, reason="unsigned"))

    def test_missing_verification_fails(self):
        responses = api()
        del responses[f"/repos/{REPO}/git/tags/{TAG_SHA}"]["verification"]
        with self.assertRaisesRegex(ValueError, "does not verify"):
            run_check(responses)

    def test_tag_of_a_tag_fails(self):
        with self.assertRaisesRegex(ValueError, "points to a tag, not to a commit"):
            run_check(api(object_type="tag"))

    def test_moved_tag_fails(self):
        with self.assertRaisesRegex(ValueError, "but this run built"):
            run_check(api(), sha="d" * 40)

    def test_a_tag_that_moves_during_the_check_fails(self):
        fetch = fetcher(api())
        moved = {"object": {"type": "tag", "sha": "b" * 40}}
        reads = []

        def fetch_and_move(path: str) -> dict:
            reads.append(path)
            return moved if reads.count(path) > 1 else fetch(path)

        with self.assertRaisesRegex(ValueError, "v0.13.0 was moved during this check"):
            verify.check(REPO, "refs/tags/v0.13.0", COMMIT, "0.13.0", fetch_and_move)

    def test_commit_ahead_of_the_default_branch_fails(self):
        with self.assertRaisesRegex(ValueError, "not on main .*ahead"):
            run_check(api(status="ahead"))

    def test_diverged_commit_fails(self):
        with self.assertRaisesRegex(ValueError, "diverged"):
            run_check(api(status="diverged"))

    def test_other_default_branch_name_is_used(self):
        lines = run_check(api(default_branch="trunk"))
        self.assertIn("is on trunk", lines[2])

    def test_missing_tag_fails(self):
        with self.assertRaisesRegex(ValueError, "HTTP 404"):
            run_check({})


class RulesetTests(unittest.TestCase):
    def rulesets(self, *sets: dict) -> list[str]:
        return verify.keeping_rulesets(REPO, "refs/tags/v0.13.0", fetcher(rulesets(*sets)))

    def test_one_ruleset_with_both_rules_is_enough(self):
        self.assertEqual(self.rulesets({}), ["Rules 1"])

    def test_two_rulesets_can_each_have_one_of_the_rules(self):
        self.assertEqual(self.rulesets({"rules": ["update"]}, {"rules": ["update", "deletion"]}), ["Rules 1", "Rules 2"])

    def test_a_ruleset_that_adds_nothing_is_not_named(self):
        self.assertEqual(self.rulesets({"rules": ["required_signatures"]}, {}, {}), ["Rules 2"])

    def test_a_ruleset_after_those_that_are_enough_is_not_read(self):
        fetch = mock.Mock(side_effect=fetcher(rulesets({"rules": ["update"]}, {"rules": ["deletion"]}, {})))
        self.assertEqual(verify.keeping_rulesets(REPO, "refs/tags/v0.13.0", fetch), ["Rules 1", "Rules 2"])
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [LIST, *(f"/repos/{REPO}/rulesets/{n}" for n in (1, 2))])

    def test_a_ruleset_that_cannot_be_read_does_not_matter_when_the_others_are_enough(self):
        fetch = fetcher(rulesets({}, {"rules": ["update"]}, {"rules": ["deletion"]}))
        for error in (ValueError("HTTP 404"), TimeoutError("timed out"), http.client.IncompleteRead(b"")):
            def fetch_or_fail(path: str, error: Exception = error) -> object:
                if path.endswith("/rulesets/1"):
                    raise error
                return fetch(path)
            with self.subTest(error=error):
                self.assertEqual(verify.keeping_rulesets(REPO, "refs/tags/v0.13.0", fetch_or_fail), ["Rules 2", "Rules 3"])

    def test_a_ruleset_that_cannot_be_read_is_the_error_when_the_others_are_not_enough(self):
        answers = rulesets({"rules": ["update"]}, {}, {})
        del answers[f"/repos/{REPO}/rulesets/2"], answers[f"/repos/{REPO}/rulesets/3"]
        with self.assertRaisesRegex(ValueError, "rulesets/2 returned HTTP 404"):
            verify.keeping_rulesets(REPO, "refs/tags/v0.13.0", fetcher(answers))

    def test_a_pattern_is_read_as_on_github(self):
        for pattern, one, two in (
            ("refs/tags/*", True, False),
            ("refs/tags/v[0-9]*", True, False),
            ("refs/tags/v[!0-9]*", False, False),
            ("refs/tags/v[^0-9]*", False, False),
            ("refs/tags/[^a]*", True, False),
            ("refs/tags/[a-w]?.0", True, False),
            ("refs/tags/v[.0-9]*", True, False),
            ("refs/tags/**/*", True, True),
            ("refs/tags/**/v1.0", True, False),
            ("refs/tags/**/0", False, True),
            ("refs/**/*", True, True),
            ("**/*", True, True),
            ("refs/tags/**", True, False),
            ("refs/tags/v**/*", False, True),
            ("refs/tags/v1.0/**/*", False, False),
            ("refs/tags", False, False),
        ):
            with self.subTest(pattern=pattern):
                self.assertEqual([verify._matches(ref, [pattern]) for ref in ("refs/tags/v1.0", "refs/tags/v1/0")], [one, two])

    def test_a_ruleset_that_is_not_clear_is_the_error_when_the_others_are_not_enough(self):
        for pattern in (r"refs/tags/\v*", r"refs/tags/v\*", r"refs/tags/**\/*", "refs/tags/v[^/]*", r"refs/tags/v[\d]*",
                        "refs/tags/v[!]*", "refs/tags/v[]", "refs/tags/v[+--]*", "refs/tags/v[0", "refs/tags/v0]"):
            for unclear in ({"include": [pattern]}, {"exclude": ["refs/tags/x*", pattern]}):
                with self.subTest(unclear=unclear):
                    with self.assertRaises(ValueError) as caught:
                        self.rulesets(unclear, {"rules": ["update"]})
                    self.assertIn(f"The pattern {pattern} of a ruleset cannot be read here", str(caught.exception))
                    self.assertEqual(self.rulesets(unclear, {}), ["Rules 2"])

    def test_a_ruleset_without_tags_is_the_error_when_the_others_are_not_enough(self):
        for conditions in ({}, None, {"repository_name": {}}):
            answers = rulesets({}, {})
            answers[f"/repos/{REPO}/rulesets/1"]["conditions"] = conditions
            with self.subTest(conditions=conditions):
                self.assertEqual(verify.keeping_rulesets(REPO, "refs/tags/v0.13.0", fetcher(answers)), ["Rules 2"])
                del answers[LIST][1]
                with self.assertRaisesRegex(ValueError, "The ruleset Rules 1 does not say which tags it is for"):
                    verify.keeping_rulesets(REPO, "refs/tags/v0.13.0", fetcher(answers))

    def test_a_ruleset_without_a_keeping_rule_does_not_have_to_be_clear(self):
        with self.assertRaisesRegex(ValueError, "No active ruleset of .* stops deleting and moving"):
            self.rulesets({"rules": ["non_fast_forward"], "include": ["\\"]})

    def test_patterns_that_name_the_tag(self):
        for include in (["~ALL"], ["refs/tags/*"], ["refs/tags/v0.13.0"], ["refs/tags/x*", "refs/tags/v*.*.*"]):
            with self.subTest(include=include):
                self.assertEqual(self.rulesets({"include": include, "exclude": ["refs/tags/v1*"]}), ["Rules 1"])

    def test_without_a_ruleset_for_the_tag_a_release_fails(self):
        both = "stops deleting and moving v0.13.0, so the release could"
        for sets in ([], [{"enforcement": "evaluate"}], [{"enforcement": "disabled"}], [{"target": "branch"}],
                     [{"include": ["refs/tags/x*"]}], [{"include": ["refs/*"]}], [{"include": ["*"]}], [{"include": []}],
                     [{"exclude": ["refs/tags/v0*"]}], [{"exclude": ["~ALL"]}], [{"rules": ["non_fast_forward"]}]):
            with self.subTest(sets=sets), self.assertRaisesRegex(ValueError, both):
                self.rulesets(*sets)

    def test_a_rule_that_is_missing_is_named(self):
        with self.assertRaisesRegex(ValueError, "stops moving v0.13.0"):
            self.rulesets({"rules": ["deletion", "non_fast_forward"]})
        with self.assertRaisesRegex(ValueError, "stops deleting v0.13.0"):
            self.rulesets({"rules": ["update"]}, {"rules": ["update"]})

    def test_the_check_of_a_tag_needs_one(self):
        with self.assertRaisesRegex(ValueError, f"No active ruleset of {REPO} "):
            run_check({**api(), **rulesets()})


class MainTests(unittest.TestCase):
    ENV = {"GITHUB_REPOSITORY": REPO, "GITHUB_REF": "refs/tags/v0.13.0", "GITHUB_SHA": COMMIT,
           "EXPECTED_VERSION": "0.13.0"}

    def run_main(self, responses: dict, **env: str) -> tuple[int, str]:
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {**self.ENV, **env}, clear=True), redirect_stdout(stdout):
            code = verify.main(fetcher(responses))
        return code, stdout.getvalue()

    def test_passing_check_prints_the_details(self):
        code, stdout = self.run_main(api())
        self.assertEqual(code, 0)
        self.assertIn("tagger: Maintainer", stdout)

    def test_the_output_has_the_commit_also_when_the_run_has_the_tag_object(self):
        for sha in (COMMIT, TAG_SHA):
            with self.subTest(sha=sha), tempfile.TemporaryDirectory() as folder:
                output = os.path.join(folder, "output")
                self.assertEqual(self.run_main(api(), GITHUB_SHA=sha, GITHUB_OUTPUT=output)[0], 0)
                with open(output, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), f"commit={COMMIT}\n")

    def test_a_failing_check_gives_no_output(self):
        with tempfile.TemporaryDirectory() as folder:
            output = os.path.join(folder, "output")
            self.assertEqual(self.run_main(api(verified=False), GITHUB_OUTPUT=output)[0], 1)
            self.assertFalse(os.path.exists(output))

    def test_failing_check_returns_1_with_an_error_annotation(self):
        code, stdout = self.run_main(api(verified=False, reason="unsigned"))
        self.assertEqual(code, 1)
        self.assertTrue(stdout.startswith("::error::"))

    def test_missing_environment_returns_1(self):
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), redirect_stdout(stdout):
            self.assertEqual(verify.main(fetcher(api())), 1)
        self.assertIn("GITHUB_REPOSITORY", stdout.getvalue())

    def test_an_answer_that_breaks_off_returns_1_with_an_error_annotation(self):
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, self.ENV, clear=True), redirect_stdout(stdout):
            code = verify.main(mock.Mock(side_effect=http.client.IncompleteRead(b"{")))
        self.assertEqual(code, 1)
        self.assertTrue(stdout.getvalue().startswith("::error::IncompleteRead"))

    def test_without_a_fetcher_the_api_is_used_with_the_configured_url_and_token(self):
        response = mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(b'{"object": {"type": "commit", "sha": "x"}}')
        stdout = io.StringIO()
        env = {**self.ENV, "GITHUB_API_URL": "https://api.example.test", "GITHUB_TOKEN": "secret"}
        with mock.patch.dict(os.environ, env, clear=True), redirect_stdout(stdout), \
                mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            code = verify.main()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, f"https://api.example.test/repos/{REPO}/git/ref/tags/v0.13.0")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertEqual(code, 1)
        self.assertIn("lightweight tag", stdout.getvalue())

    def test_runs_as_a_program(self):
        env = {**self.ENV, "GITHUB_REF": "refs/heads/main"}
        with mock.patch.object(sys, "argv", ["verify_tag.py"]), mock.patch.dict(os.environ, env, clear=True), \
                redirect_stdout(io.StringIO()) as stdout, self.assertRaises(SystemExit) as raised:
            runpy.run_path(verify.__file__, run_name="__main__")
        self.assertEqual(raised.exception.code, 1)
        self.assertIn("must run on a tag", stdout.getvalue())


class ApiFetcherTests(unittest.TestCase):
    def test_sends_the_token_and_parses_json(self):
        response = mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(b'{"default_branch": "main"}')
        with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            result = verify.api_fetcher("https://api.example.test/", "secret")(f"/repos/{REPO}")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, f"https://api.example.test/repos/{REPO}")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertEqual(result, {"default_branch": "main"})

    def test_no_token_sends_no_authorization(self):
        response = mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(b"{}")
        with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            verify.api_fetcher("https://api.example.test", "")("/x")
        self.assertIsNone(urlopen.call_args.args[0].get_header("Authorization"))

    def test_a_temporary_failure_is_tried_again(self):
        error = verify.urllib.error.HTTPError("https://api.example.test/x", 502, "Bad Gateway", {}, None)
        response = mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(b"{}")
        with mock.patch("urllib.request.urlopen", side_effect=[error, response]), \
                mock.patch.object(verify.http_retry.time, "sleep") as sleep, redirect_stdout(io.StringIO()):
            self.assertEqual(verify.api_fetcher("https://api.example.test", "")("/x"), {})
        sleep.assert_called_once()

    def test_http_error_becomes_value_error(self):
        error = verify.urllib.error.HTTPError("https://api.example.test/x", 404, "Not Found", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(ValueError, "HTTP 404"):
                verify.api_fetcher("https://api.example.test", "")("/x")


if __name__ == "__main__":
    unittest.main()
