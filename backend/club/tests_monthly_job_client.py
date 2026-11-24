import io
import json
from unittest import TestCase
from urllib.error import HTTPError, URLError

from run_monthly_job import run


class FakeOpener:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    def open(self, request, **kwargs):
        self.requests.append(request)
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(json.dumps(response).encode())


class MonthlyJobClientTests(TestCase):
    key = 'client-test-key-with-at-least-32-bytes'
    result = dict(mode='simulation', month='2026-11', issued=0, eligible=2, existing=1, review=3, failed=0)

    def test_verified_fixed_https_request_contains_only_mode_and_signed_headers(self):
        opener = FakeOpener([self.result])
        self.assertEqual(run('simulation', self.key, opener=opener), self.result)
        request = opener.requests[0]
        self.assertEqual(request.full_url, 'https://club-ayuwn.onrender.com/api/jobs/mensualidades/')
        self.assertEqual(json.loads(request.data), {'mode':'simulation'})
        self.assertEqual(len(request.get_header('X-club-signature')), 64)
        self.assertNotIn(self.key, str(request.headers))

    def test_retries_wakeup_failures_and_reports_only_aggregate_counts(self):
        opener = FakeOpener([URLError('network'), HTTPError('',503,'warming',{},None), self.result])
        sleeps = []
        self.assertEqual(run('simulation',self.key,opener=opener,sleep=sleeps.append), self.result)
        self.assertEqual(sleeps, [20,20])

    def test_redirect_and_auth_failure_are_not_retried(self):
        for code in (301,302,307,403):
            with self.assertRaises(ValueError):
                run('simulation',self.key,opener=FakeOpener([HTTPError('',code,'denied',{},None)]))

    def test_bad_config_and_untrusted_response_are_rejected(self):
        for mode, key in (('delete',self.key),('apply','')):
            with self.assertRaises(ValueError):
                run(mode,key)
        for response in ({}, {**self.result,'issued':False}, {**self.result,'mode':'apply'}, {**self.result,'failed':1}):
            with self.assertRaises(ValueError):
                run('simulation',self.key,opener=FakeOpener([response]))
