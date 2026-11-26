"""Bounded signed Flow requests to fixed hosts. Provider data never directly credits debt."""
import hashlib
import hmac
import json
import re
import ssl
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

SANDBOX_API = 'https://sandbox.flow.cl/api'
MAX_RESPONSE = 64 * 1024


class FlowError(Exception):
    """A safe internal code, never an upstream body, URL or credential."""
    def __init__(self, code, *, http_status=None, provider_code=None):
        self.code = code
        self.http_status = http_status
        self.provider_code = provider_code
        super().__init__(code)

    @property
    def audit_code(self):
        suffix = f':h{self.http_status}' if self.http_status is not None else ''
        if self.provider_code is not None:
            suffix += ':f'+self.provider_code
        return self.code+suffix


@sensitive_variables('error','raw','payload')
def provider_failure(error):
    """Keep only numeric diagnostic codes, never Flow's message or signed URL."""
    provider_code=None
    try:
        raw=error.read(4097)
        if len(raw)<=4096:
            payload=json.loads(raw)
            code=payload.get('code') if isinstance(payload,dict) else None
            if type(code) in (int,str) and re.fullmatch(r'-?[0-9]{1,10}',str(code)):
                provider_code=str(code)
    except (ValueError,TypeError,AttributeError,OSError):
        pass
    return FlowError('provider_rejected' if error.code in (400,401,403) else 'provider_error',
                     http_status=error.code,provider_code=provider_code)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@sensitive_variables('secret', 'parameters', 'text')
def sign_parameters(parameters, secret):
    if 's' in parameters:
        raise ValueError('The signature must not be an input parameter')
    text = ''.join(key + str(parameters[key]) for key in sorted(parameters))
    return hmac.new(secret.encode('utf-8'), text.encode('utf-8'), hashlib.sha256).hexdigest()


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate response field')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError('Non-finite JSON number')


class FlowSandboxClient:
    environment = 'sandbox'
    api_url = SANDBOX_API
    checkout_host = 'sandbox.flow.cl'
    subject = 'Club Ayuwn - pago de prueba'
    @sensitive_variables('self', 'api_key', 'secret_key')
    def __init__(self, *, api_key, secret_key, environment, opener=None):
        if environment != self.environment:
            raise FlowError('sandbox_required' if self.environment == 'sandbox' else 'production_required')
        if any(not isinstance(key, str) or not 16 <= len(key) <= 512 or
               key != key.strip() or any(ord(c) < 33 or ord(c) > 126 for c in key)
               for key in (api_key, secret_key)) or api_key == secret_key:
            raise FlowError('not_configured')
        if secret_key in (settings.SECRET_KEY, settings.JWT_SIGNING_KEY, settings.MONTHLY_JOB_SECRET):
            raise FlowError('independent_key_required')
        self.api_key = api_key
        self.secret_key = secret_key
        self.opener = opener or build_opener(
            HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())), NoRedirect())

    @classmethod
    def from_settings(cls):
        return cls(api_key=settings.FLOW_API_KEY, secret_key=settings.FLOW_SECRET_KEY,
                   environment=settings.FLOW_ENVIRONMENT)

    @sensitive_variables('self', 'parameters', 'request', 'payload', 'raw', 'response')
    def check_connection(self, day):
        if type(day) is not date:
            raise ValueError('A server calendar date is required')
        parameters = {'apiKey': self.api_key, 'date': day.isoformat(), 'start': '0', 'limit': '1'}
        parameters['s'] = sign_parameters(parameters, self.secret_key)
        request = Request(self.api_url + '/payment/getTransactions?' + urlencode(parameters),
                          method='GET', headers={'Accept': 'application/json'})
        try:
            with self.opener.open(request, timeout=15) as response:
                if response.status != 200:
                    raise FlowError('provider_error')
                if response.headers.get_content_type() != 'application/json':
                    raise FlowError('invalid_response')
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise FlowError('invalid_response')
            payload = json.loads(raw, object_pairs_hook=strict_object, parse_constant=reject_constant)
            if (not isinstance(payload, dict) or type(payload.get('total')) is not int or
                    payload['total'] < 0 or type(payload.get('hasMore')) not in (int, bool) or
                    payload['hasMore'] not in (0, 1) or not isinstance(payload.get('data'), (list, str))):
                raise FlowError('invalid_response')
        except HTTPError as error:
            code = ('redirect_rejected' if 300 <= error.code < 400 else
                    'provider_rejected' if error.code in (400, 401, 403) else 'provider_error')
            raise FlowError(code) from None
        except (URLError, TimeoutError, OSError):
            raise FlowError('connection_unconfirmed') from None
        except (ValueError, RecursionError):
            raise FlowError('invalid_response') from None
        # Intentionally discard all provider transaction/payer data.
        return {'connected': True, 'environment': self.environment, 'payment_creation_available':
                settings.FLOW_ENABLED and (self.environment == 'sandbox' or settings.FLOW_PRODUCTION_ENABLED)}

    @sensitive_variables('self','parameters','request','raw','payload','token')
    def _payment_request(self, endpoint, parameters, *, post=False):
        parameters = {**parameters, 'apiKey': self.api_key}
        parameters['s'] = sign_parameters(parameters, self.secret_key)
        encoded = urlencode(parameters)
        url = self.api_url + '/' + endpoint
        headers = {'Accept':'application/json'}
        if post:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        request = Request(url if post else url+'?'+encoded, data=encoded.encode() if post else None,
                          headers=headers, method='POST' if post else 'GET')
        try:
            with self.opener.open(request,timeout=15) as response:
                if response.status != 200 or response.headers.get_content_type() != 'application/json':
                    raise FlowError('invalid_response')
                raw = response.read(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE:
                raise FlowError('invalid_response')
            payload = json.loads(raw,object_pairs_hook=strict_object,parse_constant=reject_constant,parse_float=Decimal)
            if not isinstance(payload,dict):
                raise FlowError('invalid_response')
            return payload
        except HTTPError as error:
            raise provider_failure(error) from None
        except (URLError, OSError, TimeoutError):
            raise FlowError('connection_unconfirmed') from None
        except (ValueError, RecursionError):
            raise FlowError('invalid_response') from None

    def create_payment(self, reference, amount, email, confirmation_url, return_url):
        if not settings.FLOW_ENABLED:
            raise FlowError('disabled')
        if self.environment == 'production' and (not settings.FLOW_PRODUCTION_ENABLED or not 351 <= amount <= 1000):
            raise FlowError('production_disabled')
        payload = self._payment_request('payment/create', {
            'commerceOrder':reference,'subject':self.subject, 'currency':'CLP',
            'amount':str(amount),'email':email,'urlConfirmation':confirmation_url,'urlReturn':return_url,
            'timeout':'1800','paymentMethod':'1' if self.environment == 'production' else '9',
        },post=True)
        token = payload.get('token')
        url = payload.get('url')
        flow_id = payload.get('flowOrder')
        if (not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,512}',token) or
                not isinstance(url,str) or len(url)>1400 or type(flow_id) is not int or not 0<flow_id<2**63):
            raise FlowError('invalid_response')
        try:
            target = urlsplit(url)
        except ValueError:
            raise FlowError('invalid_response') from None
        if (target.scheme!='https' or target.netloc!=self.checkout_host or target.query or target.fragment or
                target.username or target.password):
            raise FlowError('invalid_response')
        return {'flow_id':flow_id,'token':token,'checkout_url':url+'?'+urlencode({'token':token})}

    def payment_status(self, reference, *, token=None):
        payload = self._payment_request('payment/getStatus' if token else 'payment/getStatusByCommerceId',
                                        {'token':token} if token else {'commerceId':reference})
        try:
            amount = Decimal(str(payload['amount']))
            if (not amount.is_finite() or amount!=amount.to_integral_value() or not 0<amount<=2147483647 or
                    isinstance(payload['amount'],bool) or payload.get('currency')!='CLP' or
                    type(payload.get('flowOrder')) is not int or not 0<payload['flowOrder']<2**63 or
                    type(payload.get('status')) is not int or payload['status'] not in (1,2,3,4) or
                    not isinstance(payload.get('commerceOrder'),str) or payload.get('merchantId') not in (None,'')):
                raise ValueError
        except (KeyError,ValueError,InvalidOperation):
            raise FlowError('invalid_response') from None
        return {'flow_id':payload['flowOrder'],'reference':payload['commerceOrder'],
                'amount':int(amount),'status':payload['status']}


class FlowProductionClient(FlowSandboxClient):
    environment = 'production'
    api_url = 'https://www.flow.cl/api'
    checkout_host = 'www.flow.cl'
    subject = 'Club Ayuwn - demostracion real autorizada'

    @classmethod
    def from_settings(cls):
        key, secret = settings.FLOW_PRODUCTION_API_KEY, settings.FLOW_PRODUCTION_SECRET_KEY
        if key == settings.FLOW_API_KEY or secret == settings.FLOW_SECRET_KEY:
            raise FlowError('independent_key_required')
        return cls(api_key=key, secret_key=secret, environment='production')


def client_for_environment(environment):
    if environment == 'sandbox':
        return FlowSandboxClient.from_settings()
    if environment == 'production':
        return FlowProductionClient.from_settings()
    raise FlowError('invalid_environment')
