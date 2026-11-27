import io
import json
import ssl
from datetime import datetime, timedelta, timezone
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
import jwt

from .firebase_client import (
    FirebaseClient, FirebaseError, MAX_RESPONSE, MESSAGING_SCOPE, NoRedirect,
    TIMEOUT, TOKEN_URL,
)

PROJECT = 'club-ayuwn-demo'
FID = 'c'+'a'*21
ACCESS = 'ya29.'+'sensitive-test-token'*3


class Response(io.BytesIO):
    def __init__(self, payload, *, status=200, content_type='application/json'):
        super().__init__(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        self.status = status
        self.headers = Message()
        self.headers['Content-Type'] = content_type


class Opener:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, **options):
        self.requests.append((request, options))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def oauth(**changes):
    return Response({'access_token': ACCESS, 'expires_in': 3600, 'token_type': 'Bearer', **changes})


def accepted(**changes):
    return Response({'name': f'projects/{PROJECT}/messages/test-message', **changes})


class FirebaseClientTests(SimpleTestCase):
    def test_notice_retry_has_stable_android_tag_and_urgent_priority_without_private_content(self):
        opener = Opener(oauth(), accepted())
        self.gateway(opener).send_notice_signal(FID, event_key='b'*32, urgent=True)
        message = json.loads(opener.requests[1][0].data)['message']
        self.assertEqual(message['android']['collapse_key'], 'b'*32)
        self.assertEqual(message['android']['notification']['tag'], 'b'*32)
        self.assertEqual(message['android']['priority'], 'high')
        self.assertEqual(message['data'], {'type':'club_notice', 'delivery_id':'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'})
        self.assertEqual(message['notification']['body'], 'Tienes un aviso para consultar.')

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.info = {
            'type': 'service_account', 'project_id': PROJECT,
            'client_email': f'club-ayuwn-fcm@{PROJECT}.iam.gserviceaccount.com',
            'token_uri': TOKEN_URL, 'private_key_id': 'a'*40,
            'private_key': cls.key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()).decode(),
        }

    def gateway(self, opener, *, changes=None, raw=None):
        payload = json.dumps({**self.info, **(changes or {})}).encode() if raw is None else raw
        with patch('club.firebase_client.Path.open', return_value=io.BytesIO(payload)):
            return FirebaseClient(credential_path='private-test-key.json', project_id=PROJECT, opener=opener)

    def fails(self, callback, code):
        with self.assertRaises(FirebaseError) as caught:
            callback()
        self.assertEqual(caught.exception.code, code)
        for secret in (ACCESS, FID, self.info['private_key'], 'provider-private-data'):
            self.assertNotIn(secret, str(caught.exception))

    def test_oauth_assertion_is_signed_scoped_and_sent_only_to_fixed_google_endpoint(self):
        opener = Opener(oauth())
        self.assertEqual(self.gateway(opener).check_credentials(),
                         {'authenticated': True, 'message_sent': False})
        request, options = opener.requests[0]
        self.assertEqual((request.full_url, request.method, options['timeout']), (TOKEN_URL, 'POST', TIMEOUT))
        form = parse_qs(request.data.decode())
        claims = jwt.decode(form['assertion'][0], self.key.public_key(),
                            algorithms=['RS256'], audience=TOKEN_URL)
        self.assertEqual(claims['scope'], MESSAGING_SCOPE)
        self.assertEqual(claims['iss'], self.info['client_email'])
        self.assertLessEqual(claims['exp']-claims['iat'], 3600)
        self.assertEqual(form['grant_type'], ['urn:ietf:params:oauth:grant-type:jwt-bearer'])
        self.assertEqual(len(opener.requests), 1)

    def test_send_is_generic_targets_one_fid_and_does_not_claim_delivery(self):
        opener = Opener(oauth(), accepted())
        result = self.gateway(opener).send_notice_signal(FID)
        self.assertEqual(result, {'accepted': True, 'validation_only': False})
        request, options = opener.requests[1]
        self.assertEqual(request.full_url, f'https://fcm.googleapis.com/v1/projects/{PROJECT}/messages:send')
        self.assertEqual(request.get_header('Authorization'), 'Bearer '+ACCESS)
        payload = json.loads(request.data)
        self.assertFalse(payload['validate_only'])
        self.assertEqual(set(payload['message']), {'fid', 'notification', 'android'})
        self.assertEqual(payload['message']['fid'], FID)
        self.assertEqual(payload['message']['notification'],
                         {'title': 'Club Ayüwn', 'body': 'Tienes un aviso para consultar.'})
        self.assertEqual(payload['message']['android']['notification']['visibility'], 'PRIVATE')
        self.assertEqual(payload['message']['android']['ttl'], '300s')
        self.assertEqual(options['timeout'], TIMEOUT)

    def test_binding_proof_is_data_only_without_names_or_django_session(self):
        opener = Opener(oauth(), accepted())
        identifier, nonce = uuid4(), 'n'*43
        self.gateway(opener).send_binding_challenge(FID, identifier, nonce)
        message = json.loads(opener.requests[1][0].data)['message']
        self.assertEqual(message['data'], {'type': 'device_binding', 'request_id': str(identifier), 'nonce': nonce})
        self.assertNotIn('notification', message)
        self.assertEqual(message['android']['ttl'], '120s')

    def test_validation_never_sends_and_cached_oauth_is_reused(self):
        opener = Opener(oauth(), accepted(), accepted())
        client = self.gateway(opener)
        self.assertTrue(client.validate_destination(FID)['validation_only'])
        self.assertFalse(client.send_notice_signal(FID)['validation_only'])
        self.assertEqual([r.full_url for r, _ in opener.requests].count(TOKEN_URL), 1)
        self.assertTrue(json.loads(opener.requests[1][0].data)['validate_only'])

    def test_expired_token_is_refreshed_before_send(self):
        opener = Opener(oauth(), oauth(), accepted())
        client = self.gateway(opener)
        client.check_credentials()
        client._credentials.expiry = datetime.now(timezone.utc).replace(tzinfo=None)-timedelta(minutes=1)
        client.send_notice_signal(FID)
        self.assertEqual([r.full_url for r, _ in opener.requests].count(TOKEN_URL), 2)

    def test_invalid_recipient_is_rejected_before_oauth(self):
        opener = Opener()
        client = self.gateway(opener)
        for fid in ('', None, 'x'*2048, FID+'\n', 'https://evil.example', '../'+FID):
            self.fails(lambda: client.send_notice_signal(fid), 'invalid_recipient')
        self.assertFalse(opener.requests)

    def test_wrong_project_identity_type_or_token_url_never_sends_credentials(self):
        for changes in ({'project_id': 'other-project'}, {'type': 'authorized_user'},
                        {'client_email': 'firebase-adminsdk@club-ayuwn-demo.iam.gserviceaccount.com'},
                        {'token_uri': 'https://evil.example/token'}, {'private_key': 'provider-private-data'}):
            opener = Opener()
            self.fails(lambda: self.gateway(opener, changes=changes), 'credentials_invalid')
            self.assertFalse(opener.requests)

    def test_duplicate_oversized_and_non_object_key_files_fail_safely(self):
        for raw in (b'{"type":"service_account","type":"other"}', b'[]', b'{',
                    b'x'*(MAX_RESPONSE+1), b'{"private_key":NaN}'):
            self.fails(lambda: self.gateway(Opener(), raw=raw), 'credentials_invalid')

    def test_missing_config_fails_without_network_or_database(self):
        with override_settings(GOOGLE_APPLICATION_CREDENTIALS='', FIREBASE_PROJECT_ID=''):
            self.fails(FirebaseClient.from_settings, 'not_configured')
        with patch('club.firebase_client.Path.open', side_effect=OSError('provider-private-data')):
            self.fails(lambda: FirebaseClient(credential_path='missing.json', project_id=PROJECT),
                       'credentials_invalid')

    def test_malformed_oauth_success_is_not_authenticated(self):
        for changes in ({'access_token': None}, {'access_token': 'short'},
                        {'access_token': ACCESS+'\r\nX: injected'}, {'expires_in': '3600'},
                        {'expires_in': -1}, {'expires_in': True}, {'token_type': 'other'},
                        {'token_type': None}, {'token_type': []}):
            opener = Opener(oauth(**changes))
            self.fails(self.gateway(opener).check_credentials, 'invalid_response')
            self.assertEqual(len(opener.requests), 1)

    def test_redirects_and_oauth_rejections_are_not_retried_or_exposed(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, None, None, None))
        for status, code in ((302, 'redirect_rejected'), (401, 'auth_rejected'),
                             (403, 'auth_rejected'), (503, 'provider_unavailable')):
            error = HTTPError(TOKEN_URL, status, 'provider-private-data', {}, io.BytesIO(b'provider-private-data'))
            opener = Opener(error)
            self.fails(self.gateway(opener).check_credentials, code)
            self.assertEqual(len(opener.requests), 1)

    def test_auth_transport_rejects_other_destinations_or_methods(self):
        opener = Opener()
        client = self.gateway(opener)
        self.fails(lambda: client._refresh_request('https://evil.example', method='POST', body=b'secret'),
                   'auth_endpoint_rejected')
        self.fails(lambda: client._refresh_request(TOKEN_URL, method='GET', body=b'secret'),
                   'auth_endpoint_rejected')
        self.assertFalse(opener.requests)

    def test_network_or_tls_failure_never_claims_a_send_or_retries(self):
        for error in (TimeoutError('provider-private-data'), URLError(ACCESS), ssl.SSLError(ACCESS)):
            opener = Opener(error)
            self.fails(self.gateway(opener).check_credentials, 'auth_unconfirmed')
            self.assertEqual(len(opener.requests), 1)
            opener = Opener(oauth(), error)
            self.fails(lambda: self.gateway(opener).send_notice_signal(FID), 'send_unconfirmed')
            self.assertEqual(len(opener.requests), 2)

    def test_provider_acceptance_requires_a_receipt_from_the_expected_project(self):
        for response in (Response({}), accepted(name='projects/other/messages/123'),
                         accepted(name=f'projects/{PROJECT}/messages/'),
                         Response(b'not json'), Response(b'<html>', content_type='text/html'),
                         Response(b' '*(MAX_RESPONSE+1)), Response(b'{"name":NaN}'),
                         Response(b'{"name":"a","name":"b"}')):
            opener = Opener(oauth(), response)
            self.fails(lambda: self.gateway(opener).send_notice_signal(FID), 'invalid_response')

    def test_unregistered_requires_documented_fcm_error_not_any_404(self):
        for details, expected in (([], 'provider_rejected'),
            ([{'@type': 'type.googleapis.com/google.firebase.fcm.v1.FcmError',
               'errorCode': 'UNREGISTERED'}], 'recipient_unregistered')):
            body = json.dumps({'error': {'message': 'provider-private-data', 'details': details}}).encode()
            error = HTTPError('https://fcm.googleapis.com', 404, 'secret', {}, io.BytesIO(body))
            self.fails(lambda: self.gateway(Opener(oauth(), error)).send_notice_signal(FID), expected)

    def test_tls_certificate_and_hostname_verification_are_enabled(self):
        with patch('club.firebase_client.build_opener') as factory:
            self.gateway(None)
        https, redirect = factory.call_args.args
        self.assertTrue(https._context.check_hostname)
        self.assertEqual(https._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertIsInstance(redirect, NoRedirect)

    def test_management_diagnostic_does_not_send_or_expose_a_token(self):
        opener = Opener(oauth())
        output = io.StringIO()
        with patch('club.firebase_client.FirebaseClient.from_settings', return_value=self.gateway(opener)):
            call_command('check_firebase_credentials', stdout=output)
        self.assertEqual(json.loads(output.getvalue()), {'authenticated': True, 'message_sent': False})
        self.assertEqual(len(opener.requests), 1)
        with patch('club.firebase_client.FirebaseClient.from_settings', side_effect=FirebaseError('credentials_invalid')):
            with self.assertRaisesMessage(CommandError, 'Firebase: credentials_invalid'):
                call_command('check_firebase_credentials', stdout=output)
