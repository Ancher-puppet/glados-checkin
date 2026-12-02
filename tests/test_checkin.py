import unittest
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
from unittest.mock import MagicMock, patch

from checkin import CheckinError, checked_today, classify, credentials, prepare_checkin, redact, verification_info, verified_browser


class ResultTests(unittest.TestCase):
    def test_verification_rejections_are_never_success(self):
        for response in ({"code": 5}, {"code": 4, "reason": "device-mismatch"},
                         {"code": -2}, {"code": 2, "reason": "turnstile"},
                         {"code": False}, {"code": "0"}, {"code": 999}, []):
            with self.subTest(response=response), self.assertRaises(CheckinError):
                classify(response)

    def test_ambiguous_old_success_code_needs_ledger(self):
        self.assertEqual(classify({"code": 1}), "needs_confirmation")

    def test_new_and_repeated_success_are_distinct(self):
        self.assertEqual(classify({"code": 0}), "success")
        self.assertEqual(classify({"code": 0, "repeated": True}), "already_checked")

    def test_beijing_midnight_and_milliseconds(self):
        for time in ("2026-11-14T16:00:00Z", 1794672000, 1794672000000):
            self.assertTrue(checked_today({"code": 0, "history": [
                {"business": "checkin", "time": time}]}, date(2026, 11, 15)))

    def test_yesterday_other_business_and_unknown_dates_do_not_skip(self):
        for record in ({"business": "checkin", "time": "2026-11-14T15:59:59Z"},
                       {"business": "exchange", "time": "2026-11-15T00:00:00Z"},
                       {"business": "checkin", "time": "2026-11-15T00:00:00"},
                       {"business": "checkin", "time": None},
                       {"business": "checkin", "time": True}):
            self.assertFalse(checked_today({"code": 0, "history": [record]}, date(2026, 11, 15)))

    def test_missing_ledger_is_not_proof(self):
        for response in ({"code": 0}, {"code": -2, "history": []}, {"code": False}, []):
            self.assertFalse(checked_today(response))

    def test_cookie_value_keeps_equals(self):
        cookies, _ = credentials({"GLADOS_COOKIE": "Cookie: session=abc==; signature=xyz",
                                  "GLADOS_USER_AGENT": "test-agent"})
        self.assertEqual(cookies[0]["value"], "abc==")
        self.assertEqual(cookies[0]["url"], "https://glados.cloud/")

    def test_credentials_reject_header_injection(self):
        with self.assertRaises(CheckinError):
            credentials({"GLADOS_COOKIE": "a=b\nInjected: yes", "GLADOS_USER_AGENT": "agent"})

    def test_secret_redaction(self):
        cookies = [{"value": 'secret"value'}]
        self.assertEqual(redact('echo secret"value', cookies), "echo [REDACTED]")

    def test_repeated_checkin_cannot_prove_failed_verification(self):
        for payload in ({"nonce": "private", "tsState": "timeout"},
                        {"nonce": "private", "tsState": "error"},
                        {"nonce": "private", "tsState": "ok"}, {}):
            self.assertFalse(verified_browser(verification_info(payload)))

    def test_verification_diagnostics_never_include_secrets(self):
        info = verification_info({"nonce": "secret-nonce", "proof": "secret-proof",
                                  "turnstile": "secret-token", "tsState": "ok"})
        self.assertTrue(verified_browser(info))
        self.assertNotIn("secret", str(info))
        self.assertTrue(verified_browser(verification_info({"nonce": "private", "tsState": "off"})))


class VerificationRetryTests(unittest.TestCase):
    def setUp(self):
        self.page = MagicMock()
        pending = self.page.expect_response.return_value.__enter__.return_value
        pending.value.json.return_value = {"code": 0, "nonce": "test-only", "turnstile": True}

    @patch("native_chrome.wait_for_verification", side_effect=[False, True])
    def test_reloads_once_before_returning_submit_button(self, verify):
        with redirect_stdout(StringIO()):
            self.assertIs(prepare_checkin(self.page, native=True), self.page.get_by_role.return_value)
        self.assertEqual(self.page.goto.call_count, 2)
        self.assertEqual(verify.call_count, 2)
        self.page.get_by_role.return_value.click.assert_not_called()

    @patch("native_chrome.wait_for_verification")
    def test_verification_finishes_before_waiting_for_the_checkin_button(self, verify):
        events = []
        verify.side_effect = lambda *args: events.append("verified") or True
        button = self.page.get_by_role.return_value
        button.wait_for.side_effect = lambda **kwargs: events.append("button ready")

        with redirect_stdout(StringIO()):
            self.assertIs(prepare_checkin(self.page, native=True), button)

        self.assertEqual(events, ["verified", "button ready"])

    @patch("native_chrome.wait_for_verification", return_value=False)
    def test_never_submits_if_both_verification_attempts_time_out(self, verify):
        with redirect_stdout(StringIO()), self.assertRaisesRegex(CheckinError, "未提交签到"):
            prepare_checkin(self.page, native=True)
        self.assertEqual(verify.call_count, 2)
        self.page.get_by_role.return_value.click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
