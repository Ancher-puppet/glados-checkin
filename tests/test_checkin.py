import os
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import checkin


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
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.summary = Path(tmp.name) / 'summary'
        self.enterContext(patch.dict(os.environ, HOME=tmp.name, GLADOS_COOKIE='Cookie: id=secret==',
                                     GLADOS_USER_AGENT='agent', GITHUB_STEP_SUMMARY=str(self.summary)))
        self.stdout = self.enterContext(redirect_stdout(StringIO()))
        self.https = self.enterContext(patch('checkin.HTTPSConnection'))
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = b'{"code":0,"history":[]}'

    def tearDown(self):
        output = self.stdout.getvalue() + (self.summary.read_text() if self.summary.exists() else '')
        self.assertNotIn('secret', output)
        self.assertLessEqual(self.conn.request.call_count, 1)

    def test_missing_checkin_shows_link_and_never_submits(self):
        self.assertEqual(checkin.main(), 1)
        self.assertIn(checkin.PAGE, self.summary.read_text())
        checkin.main()
        self.https.assert_called_once_with('glados.cloud', timeout=12)
        self.conn.request.assert_called_once_with('GET', '/api/user/points',
                                                  headers={'Cookie': 'id=secret==', 'User-Agent': 'agent'})

    def test_confirmed(self):
        import json
        self.response.read.return_value = json.dumps(ledger(datetime.now(checkin.BEIJING).isoformat()))
        self.assertEqual(checkin.main(), 0)
        self.assertFalse(self.summary.exists())

    def test_timeout_no_retry_after_restart(self):
        self.conn.getresponse.side_effect = TimeoutError('secret')
        self.assertEqual(checkin.main(), 1)
        checkin.main()
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()

    def test_no_redirect_or_retry_on_rejection(self):
        for code in (301, 307, 403, 429, 503):
            self.response.status = code
            self.conn.reset_mock()
            with self.subTest(code=code), self.assertRaises(checkin.CheckinError):
                checkin.read_points(os.environ)
            self.conn.request.assert_called_once()
            self.response.read.assert_not_called()

    def test_html_is_not_a_success(self):
        self.response.read.return_value = b'<html>secret</html>'
        self.assertEqual(checkin.main(), 1)

    def test_invalid_credentials(self):
        os.environ['GLADOS_COOKIE'] = 'id=secret\nHeader: value'
        self.assertEqual(checkin.main(), 1)
        self.https.assert_not_called()
