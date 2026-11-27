import io
import json
from unittest.mock import Mock, patch
from urllib.error import URLError

from django.test import SimpleTestCase
from run_notice_push import URL, NoRedirect, run
from .notice_push_job import signature


class Response(io.BytesIO):
    status = 200


class NoticePushClientTests(SimpleTestCase):
    def payload(self, **extra):
        return {'mode':'apply', 'waiting':0, 'checked':1, 'accepted':1,
                'pending':0, 'failed':0, 'suppressed':0, 'superseded':0, **extra}

    def test_fixed_https_and_purpose_bound_signature_with_no_firebase_credentials(self):
        opener = Mock()
        opener.open.return_value = Response(json.dumps(self.payload()).encode())
        result = run('apply', 'x'*48, opener=opener)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, URL)
        self.assertEqual(json.loads(request.data), {'mode':'apply'})
        self.assertEqual(request.get_header('X-club-signature'),
            signature('x'*48, request.get_header('X-club-timestamp'), request.data))
        self.assertEqual(result, self.payload())
        self.assertIsNone(NoRedirect().redirect_request(None, None, None, None, None, None))

    def test_timeout_can_retry_without_creating_a_new_notice(self):
        opener = Mock()
        opener.open.side_effect = [URLError('private error'), Response(json.dumps(self.payload()).encode())]
        self.assertEqual(run('apply', 'x'*48, opener=opener, sleep=lambda _:None)['accepted'], 1)
        self.assertEqual(opener.open.call_count, 2)
        self.assertEqual(opener.open.call_args_list[0].args[0].data, opener.open.call_args_list[1].args[0].data)

    def test_invalid_counts_and_unbounded_batch_are_rejected(self):
        for extra in ({'checked':True}, {'accepted':5}, {'checked':3, 'accepted':3}, {'waiting':-1}):
            opener = Mock()
            opener.open.return_value = Response(json.dumps(self.payload(**extra)).encode())
            with self.assertRaises(ValueError):
                run('apply', 'x'*48, opener=opener)

    def test_missing_secret_or_arbitrary_mode_never_connects(self):
        opener = Mock()
        for mode, key in (('apply',''), ('send-all','x'*48)):
            with self.assertRaises(ValueError):
                run(mode, key, opener=opener)
        opener.open.assert_not_called()
