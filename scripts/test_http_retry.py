"""Unit tests for http_retry.py. Run with: python -m unittest discover -s scripts -v"""

import contextlib
import http.client
import io
import unittest
import urllib.error
import urllib.request
from unittest import mock

import http_retry

URL = "https://example.test/index.json"


def http_error(status):
    return urllib.error.HTTPError(URL, status, "Status", {}, None)


def answer(body):
    response = mock.MagicMock()
    response.__enter__.return_value = io.BytesIO(body)
    return response


class ReadTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(http_retry.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        self.out = io.StringIO()

    def read(self, *answers):
        with mock.patch("urllib.request.urlopen", side_effect=answers) as self.urlopen, contextlib.redirect_stdout(self.out):
            return http_retry.read(urllib.request.Request(URL))

    def waits(self):
        return [call.args[0] for call in self.sleep.call_args_list]

    def test_an_answer_is_returned_at_once(self):
        self.assertEqual(self.read(answer(b"body")), b"body")
        self.assertEqual(self.waits(), [])
        self.assertEqual(self.out.getvalue(), "")

    def test_no_read_waits_without_an_end(self):
        self.read(http_error(503), answer(b"body"))
        self.assertEqual([call.kwargs["timeout"] for call in self.urlopen.call_args_list], [http_retry.TIMEOUT] * 2)

    def test_a_temporary_failure_is_tried_again(self):
        self.assertEqual(self.read(http_error(503), http_error(429), answer(b"body")), b"body")
        self.assertEqual(self.waits(), [5, 15])
        self.assertEqual(self.out.getvalue().splitlines(), [
            f"{URL} could not be read (HTTP 503); trying again in 5 s",
            f"{URL} could not be read (HTTP 429); trying again in 15 s",
        ])

    def test_a_broken_connection_is_tried_again(self):
        errors = [urllib.error.URLError("no route\n::error::x"), TimeoutError(), http.client.IncompleteRead(b"")]
        self.assertEqual(self.read(*errors, answer(b"body")), b"body")
        self.assertEqual(self.waits(), [5, 15, 30])
        lines = self.out.getvalue().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("(<urlopen error no route ::error::x>)", lines[0])
        self.assertIn("(TimeoutError)", lines[1])

    def test_the_last_failure_is_raised(self):
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.read(*[http_error(503)] * 3, http_error(500))
        self.assertEqual(raised.exception.code, 500)
        self.assertEqual(self.urlopen.call_count, 4)

    def test_another_status_is_raised_at_once(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.read(http_error(404))
        self.assertEqual(self.waits(), [])

    def test_temporary_statuses(self):
        self.assertEqual([status for status in (200, 301, 401, 403, 404, 408, 410, 429, 499, 500, 502, 503, 504, 599, 600)
                          if http_retry.is_temporary(status)], [408, 429, 500, 502, 503, 504, 599])


if __name__ == "__main__":
    unittest.main(verbosity=2)
