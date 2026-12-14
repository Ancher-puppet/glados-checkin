import os
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import checkin
from checkin import submit_once as real_submit


def ledger(time, business='checkin'):
    return {'code': 0, 'history': [{'business': business, 'time': time}]}


class LedgerTests(unittest.TestCase):
    def test_beijing_midnight(self):
        today = date(2026, 11, 15)
        for t in ('2026-11-14T16:00:00Z', 1794672000, '1794672000000'):
            self.assertTrue(checkin.checked_today(ledger(t), today))
        self.assertFalse(checkin.checked_today(ledger('2026-11-14T15:59:59Z'), today))
        for other in ('exchange', 'notcheckin'):
            self.assertFalse(checkin.checked_today(ledger(1794672000, other), today))

    def test_unknown_is_not_success(self):
        for data in ([], {'code': -2}, {'code': 6, 'reason': 'bot'}, {'code': 0},
                     {'code': False, 'history': []}, ledger(True), ledger('2026-12-14T12:00:00')):
            with self.subTest(data=data), self.assertRaises(checkin.CheckinError):
                checkin.checked_today(data, date(2026, 12, 14))


class OneShotTests(unittest.TestCase):
    def setUp(self):
        self.today = datetime.now(checkin.BEIJING).date()
        self.empty = {'code': 0, 'history': []}
        self.done = ledger(datetime.now(checkin.BEIJING).isoformat())
        self.context = MagicMock()
        self.get = self.context.request.get
        self.submit = self.enterContext(patch('checkin.submit_once', return_value={'code': 0}))

    def run_case(self, *responses):
        self.get.side_effect = [MagicMock(status=200, json=lambda x=x: x) for x in responses]
        return checkin.checkin(self.context, self.today)

    def test_already_done(self):
        self.assertIn('已经签', self.run_case(self.done))
        self.submit.assert_not_called()

    @patch.dict(os.environ, {'GLADOS_CHECK_ONLY': '1'})
    def test_manual_after_daily_run_never_submits(self):
        with self.assertRaisesRegex(checkin.CheckinError, '请手动签到'):
            self.run_case(self.empty)
        self.assertIn('已经签', self.run_case(self.done))
        self.submit.assert_not_called()

    def test_check_once_and_verify(self):
        self.assertIn('签到成功', self.run_case(self.empty, self.done))
        self.submit.assert_called_once()
        self.assertEqual(self.get.call_count, 2)

    def test_missing_credit_is_not_success(self):
        with self.assertRaisesRegex(checkin.CheckinError, '暂未查到'):
            self.run_case(self.empty, self.empty)
        self.submit.assert_called_once()

    def test_ambiguous_response_requires_ledger(self):
        self.submit.return_value = {'code': 1}
        self.assertIn('已经签', self.run_case(self.empty, self.done))
        self.submit.assert_called_once()

    def test_rejected_no_retry(self):
        self.submit.side_effect = checkin.CheckinError('官网拒绝了自动签到。')
        with self.assertRaises(checkin.CheckinError):
            self.run_case(self.empty)
        self.submit.assert_called_once()
        self.get.assert_called_once()

    def test_unknown_precheck_stops(self):
        for data in (None, {'code': -2}, {'code': 0}, {'code': 6}, {'code': False}):
            with self.subTest(data=data), self.assertRaises(checkin.CheckinError):
                self.run_case(data)
        self.submit.assert_not_called()

    def test_cookie_keeps_equals(self):
        cookies, _ = checkin.credentials({'GLADOS_COOKIE': 'Cookie: id=test==; x=y',
                                          'GLADOS_USER_AGENT': 'agent'})
        self.assertEqual(cookies[0]['value'], 'test==')

    def test_failed_attempt_consumes_daily_slot(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp, GLADOS_COOKIE='id=test',
                GLADOS_USER_AGENT='agent', GITHUB_STEP_SUMMARY=str(Path(tmp) / 'summary')), \
                patch('checkin.sync_playwright', side_effect=OSError('secret')) as browser, \
                redirect_stdout(StringIO()) as output:
            self.assertEqual(checkin.main(), 1)
            self.assertIn(checkin.PAGE, (Path(tmp) / 'summary').read_text())
            self.assertEqual(checkin.main(), 0)
            browser.assert_called_once()
            self.assertNotIn('secret', output.getvalue())

    def test_duplicate_browser_post_is_blocked(self):
        page = self.context.new_page.return_value
        page.url = checkin.PAGE
        page.goto.return_value.status = 200
        first, second = MagicMock(), MagicMock()
        for route in (first, second):
            route.request.method = 'POST'
        first.fetch.return_value.status = 200
        def click(**kwargs):
            handler = self.context.route.call_args.args[1]
            handler(first)
            handler(second)
        page.get_by_role.return_value.click.side_effect = click
        response = page.expect_response.return_value.__enter__.return_value.value
        response.status = 200
        response.json.return_value = {'code': 6, 'reason': 'bot'}
        with self.assertRaisesRegex(checkin.CheckinError, '官网拒绝'):
            real_submit(self.context, self.today)
        first.fetch.assert_called_once_with(max_retries=0, max_redirects=0, timeout=15000)
        second.fetch.assert_not_called()
        second.abort.assert_called_once()
