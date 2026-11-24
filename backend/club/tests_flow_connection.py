import io
import json
from datetime import date
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import AuthSession, User
from .flow_client import FlowError, FlowSandboxClient, MAX_RESPONSE, NoRedirect, sign_parameters
from .models import ExtraordinaryCharge, MonthlyCharge
from .tests_monthly_charges import ChargeFixtures

API_KEY = 'abc-key-value-012345'
SECRET = 'flow-test-secret-value-012345'
PATH = '/api/pagos/flow/comprobar/'
CONFIG = dict(FLOW_API_KEY=API_KEY, FLOW_SECRET_KEY=SECRET, FLOW_ENVIRONMENT='sandbox', FLOW_ENABLED=False)


class FakeResponse(io.BytesIO):
    def __init__(self, body, *, status=200, content_type='application/json'):
        super().__init__(body)
        self.status = status
        self.headers = Message()
        self.headers['Content-Type'] = content_type


class FakeOpener:
    def __init__(self, body=None, error=None, **response_options):
        self.body = body if body is not None else b'{"total":0,"hasMore":0,"data":[]}'
        self.error = error
        self.options = response_options
        self.requests = []

    def open(self, request, **kwargs):
        self.requests.append((request, kwargs))
        if self.error:
            raise self.error
        return FakeResponse(self.body, **self.options)


class FlowClientTests(SimpleTestCase):
    def gateway(self, opener):
        return FlowSandboxClient(api_key=API_KEY, secret_key=SECRET, environment='sandbox', opener=opener)

    def failure(self, opener, code):
        with self.assertRaises(FlowError) as raised:
            self.gateway(opener).check_connection(date(2026,11,24))
        self.assertEqual(raised.exception.code, code)
        self.assertNotIn(SECRET, str(raised.exception))
        self.assertNotIn(API_KEY, str(raised.exception))

    def test_signature_matches_independent_hmac_vector_and_is_order_invariant(self):
        parameters = {'currency':'CLP','apiKey':API_KEY,'amount':5000}
        expected = 'f47facc438c9db199f5812cee1676dab8850ee23c14d0f04f854a883dfd95fda'
        self.assertEqual(sign_parameters(parameters,SECRET), expected)
        self.assertEqual(sign_parameters(dict(reversed(list(parameters.items()))),SECRET), expected)
        with self.assertRaises(ValueError):
            sign_parameters({**parameters,'s':'forged'},SECRET)

    def test_fixed_sandbox_get_uses_server_date_signature_and_bounded_page(self):
        opener = FakeOpener()
        result = self.gateway(opener).check_connection(date(2026,11,24))
        request, options = opener.requests[0]
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme,url.netloc,url.path,request.method),
                         ('https','sandbox.flow.cl','/api/payment/getTransactions','GET'))
        params = parse_qs(url.query)
        self.assertEqual(params['date'], ['2026-11-24'])
        self.assertEqual((params['start'],params['limit']), (['0'],['1']))
        self.assertEqual(set(params), {'apiKey','date','start','limit','s'})
        self.assertEqual(len(params['s'][0]), 64)
        self.assertNotIn(SECRET, request.full_url)
        self.assertEqual(options['timeout'], 15)
        self.assertEqual(result, dict(connected=True, environment='sandbox',payment_creation_available=False))

    def test_sensitive_provider_transaction_data_is_discarded(self):
        body = json.dumps({'total':1,'hasMore':0,'data':[{'payer':'private@example.invalid','amount':99999}]}).encode()
        result = self.gateway(FakeOpener(body)).check_connection(date(2026,11,24))
        self.assertNotIn('private', str(result))
        self.assertNotIn('99999', str(result))
        self.assertNotIn('total', result)

    def test_documented_string_data_container_is_not_returned(self):
        body = json.dumps({'total':0,'hasMore':False,'data':'[]'}).encode()
        self.assertTrue(self.gateway(FakeOpener(body)).check_connection(date(2026,11,24))['connected'])

    def test_missing_short_equal_whitespace_and_non_ascii_credentials_fail_before_transport(self):
        for api,secret in (('',SECRET),(API_KEY,''),(API_KEY,'short'),(API_KEY,API_KEY),
                           (API_KEY+' ',SECRET),(API_KEY,'secret-with-newline\n'),(API_KEY,'x'*513),
                           (API_KEY,'contraseña-secreta')):
            opener = FakeOpener()
            with self.assertRaises(FlowError):
                FlowSandboxClient(api_key=api,secret_key=secret,environment='sandbox',opener=opener)
            self.assertFalse(opener.requests)

    def test_other_environments_and_reused_application_secrets_are_rejected(self):
        for environment in ('production','https://evil.example','',None):
            with self.assertRaises(FlowError):
                FlowSandboxClient(api_key=API_KEY,secret_key=SECRET,environment=environment,opener=FakeOpener())
        with override_settings(SECRET_KEY='independent-django-secret-for-testing'):
            with self.assertRaises(FlowError):
                FlowSandboxClient(api_key=API_KEY,secret_key=settings.SECRET_KEY,environment='sandbox',opener=FakeOpener())

    def test_network_timeout_and_tls_failure_never_mean_connected(self):
        for error in (TimeoutError(SECRET),URLError(API_KEY),OSError('untrusted certificate')):
            opener = FakeOpener(error=error)
            self.failure(opener,'connection_unconfirmed')
            self.assertEqual(len(opener.requests),1)

    def test_provider_rejection_and_server_error_do_not_expose_upstream_body(self):
        for status,expected in ((400,'provider_rejected'),(401,'provider_rejected'),
                                (403,'provider_rejected'),(500,'provider_error'),(503,'provider_error')):
            self.failure(FakeOpener(error=HTTPError('https://example.invalid/?'+API_KEY,status,SECRET,{},None)),expected)

    def test_redirect_handler_and_redirect_response_never_forward_credentials(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,None,None,None))
        for status in (301,302,303,307,308):
            opener = FakeOpener(error=HTTPError('',status,'redirect',{},None))
            self.failure(opener,'redirect_rejected')
            self.assertEqual(len(opener.requests),1)

    def test_html_oversized_invalid_json_and_duplicate_fields_are_rejected(self):
        for opener in (FakeOpener(b'<html>not a receipt</html>',content_type='text/html'),
                       FakeOpener(b' '*(MAX_RESPONSE+1)),FakeOpener(b'not json'),
                       FakeOpener(b'{"total":0,"total":1,"hasMore":0,"data":[]}'),
                       FakeOpener(b'{"total":NaN,"hasMore":0,"data":[]}')):
            self.failure(opener,'invalid_response')

    def test_malformed_or_error_shaped_json_is_not_treated_as_success(self):
        for payload in ([],{}, {'code':123,'message':SECRET},
                        {'total':True,'hasMore':0,'data':[]},
                        {'total':-1,'hasMore':0,'data':[]},
                        {'total':0,'hasMore':2,'data':[]},
                        {'total':0,'hasMore':0,'data':None}):
            self.failure(FakeOpener(json.dumps(payload).encode()), 'invalid_response')

    def test_real_transport_builds_verified_tls_and_disables_redirects(self):
        with patch('club.flow_client.ssl.create_default_context') as context, \
             patch('club.flow_client.HTTPSHandler') as https, \
             patch('club.flow_client.build_opener') as opener:
            FlowSandboxClient(api_key=API_KEY,secret_key=SECRET,environment='sandbox')
        context.assert_called_once()
        self.assertTrue(context.call_args.kwargs['cafile'])
        https.assert_called_once_with(context=context.return_value)
        self.assertIsInstance(opener.call_args.args[1], NoRedirect)


@override_settings(**CONFIG)
class FlowConnectionEndpointTests(ChargeFixtures, TestCase):
    def setUp(self):
        self.prepare()
        self.opener = FakeOpener()
        transport = patch('club.flow_client.build_opener',return_value=self.opener)
        transport.start()
        self.addCleanup(transport.stop)

    def check(self, person=None, data=None, **options):
        return self.client_for(person or self.root).post(PATH, {} if data is None else data,
                                                         format='json',secure=True,**options)

    def test_admin_can_check_with_checkout_disabled_without_mutating_debt(self):
        self.issue()
        before = list(MonthlyCharge.objects.values())
        session_count = AuthSession.objects.count()
        response = self.check()
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.data['connected'])
        self.assertFalse(response.data['payment_creation_available'])
        self.assertEqual(response['Cache-Control'],'no-store')
        self.assertEqual(list(MonthlyCharge.objects.values()),before)
        self.assertFalse(ExtraordinaryCharge.objects.exists())
        self.assertEqual(AuthSession.objects.count(),session_count)
        self.assertNotIn(API_KEY,str(response.data))
        self.assertNotIn(SECRET,str(response.data))

    def test_anonymous_guardian_teacher_cannot_probe_provider_or_credentials(self):
        self.assertEqual(APIClient().post(PATH,{},format='json',secure=True).status_code,401)
        for person in (self.teacher,self.guardian,self.other):
            self.assertEqual(self.check(person).status_code,403)
        self.assertFalse(self.opener.requests)

    def test_deactivated_admin_changed_role_and_revoked_session_are_rechecked(self):
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(self.check().status_code,401)
        User.objects.filter(pk=self.root.pk).update(is_active=True,role=self.teacher.role)
        self.assertEqual(self.check().status_code,403)
        User.objects.filter(pk=self.root.pk).update(role=self.root.role)
        from django.utils import timezone
        AuthSession.objects.filter(user=self.root).update(revoked_at=timezone.now())
        self.assertEqual(self.check().status_code,401)
        self.assertFalse(self.opener.requests)

    def test_user_cannot_supply_api_host_credentials_date_token_or_amount(self):
        for body in ({'url':'https://evil.example'}, {'apiKey':API_KEY}, {'date':'2020-01-01'},
                     {'token':'any'}, {'amount':1000}, []):
            self.assertEqual(self.check(data=body).status_code,400)
        response = self.client_for(self.root).post(PATH+'?url=evil',{},format='json',secure=True)
        self.assertEqual(response.status_code,400)
        self.assertFalse(self.opener.requests)

    def test_missing_or_non_sandbox_configuration_returns_safe_unconfirmed_status(self):
        for config,code in (({'FLOW_SECRET_KEY':''},'not_configured'),
                            ({'FLOW_ENVIRONMENT':'production'},'sandbox_required')):
            with override_settings(**config):
                response = self.check()
            self.assertEqual(response.status_code,503)
            self.assertFalse(response.data['connected'])
            self.assertEqual(response.data['code'],code)
        self.assertFalse(self.opener.requests)

    def test_provider_timeout_or_invalid_credentials_does_not_claim_connection(self):
        for error,code in ((TimeoutError(SECRET),'connection_unconfirmed'),
                           (HTTPError('',401,API_KEY,{},None),'provider_rejected')):
            self.opener.error = error
            response = self.check()
            self.assertEqual(response.status_code,503)
            self.assertEqual(response.data['code'],code)
            self.assertNotIn(API_KEY,str(response.data))
            self.assertNotIn(SECRET,str(response.data))

    def test_get_does_not_call_provider_and_enabling_flag_does_not_create_checkout(self):
        self.assertEqual(self.client_for(self.root).get(PATH,secure=True).status_code,405)
        self.assertFalse(self.opener.requests)
        with override_settings(FLOW_ENABLED=True):
            response = self.check()
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.data['payment_creation_available'])
        self.assertFalse(MonthlyCharge.objects.exists())
