"""Private FCM transport. No account binding, recipient selection or delivery claim."""
import json
from pathlib import Path
import re
import ssl
from threading import Lock
from uuid import UUID
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import certifi
from django.conf import settings
from django.views.decorators.debug import sensitive_variables
from google.auth.exceptions import GoogleAuthError
from google.oauth2 import service_account

TOKEN_URL = 'https://oauth2.googleapis.com/token'
MESSAGING_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
MAX_RESPONSE = 16 * 1024
TIMEOUT = 10
PACKAGE = 'com.example.club_ayuwn'


class FirebaseError(Exception):
    """Only a local diagnostic code; never expose provider bodies or credentials."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError('Non-finite JSON number')


def _object(raw):
    value = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    if not isinstance(value, dict):
        raise ValueError('JSON object required')
    return value


@sensitive_variables()
def _read_credentials(path, project):
    try:
        if not path or not re.fullmatch(r'[a-z][a-z0-9-]{4,28}[a-z0-9]', project):
            raise FirebaseError('not_configured')
        with Path(path).open('rb') as source:
            raw = source.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError
        info = _object(raw)
        if (info.get('type') != 'service_account' or info.get('project_id') != project
                or info.get('token_uri') != TOKEN_URL
                or info.get('client_email') != f'club-ayuwn-fcm@{project}.iam.gserviceaccount.com'
                or not isinstance(info.get('private_key'), str)):
            raise ValueError
        # Do not accept other URLs, universes, impersonation or external-account config.
        safe_info = {key: info[key] for key in (
            'type', 'project_id', 'token_uri', 'client_email', 'private_key', 'private_key_id')}
        return service_account.Credentials.from_service_account_info(
            safe_info, scopes=[MESSAGING_SCOPE])
    except (OSError, KeyError, TypeError, ValueError, RecursionError, GoogleAuthError):
        raise FirebaseError('credentials_invalid') from None


class FirebaseClient:
    """Single-attempt HTTP calls, TLS verification and generic Android messages."""

    @sensitive_variables()
    def __init__(self, *, credential_path, project_id, opener=None):
        self._credentials = _read_credentials(credential_path, project_id)
        self._project = project_id
        self._lock = Lock()
        self._opener = opener or build_opener(
            HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())),
            NoRedirect())

    @classmethod
    def from_settings(cls):
        return cls(credential_path=settings.GOOGLE_APPLICATION_CREDENTIALS,
                   project_id=settings.FIREBASE_PROJECT_ID)

    @sensitive_variables()
    def _post(self, url, body, headers, *, authenticating=False):
        request = Request(url, data=body, headers=headers, method='POST')
        try:
            with self._opener.open(request, timeout=TIMEOUT) as response:
                if response.status != 200:
                    raise FirebaseError('invalid_response')
                if response.headers.get_content_type() != 'application/json':
                    raise FirebaseError('invalid_response')
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise FirebaseError('invalid_response')
            payload = _object(raw)
            return raw, payload
        except HTTPError as error:
            code = 'provider_rejected'
            if 300 <= error.code < 400:
                code = 'redirect_rejected'
            elif error.code in (401, 403):
                code = 'auth_rejected'
            elif error.code in (429, 500, 502, 503, 504):
                code = 'provider_unavailable'
            if not authenticating and error.code == 404:
                try:
                    raw = error.read(MAX_RESPONSE + 1)
                    if len(raw) <= MAX_RESPONSE:
                        detail = _object(raw).get('error', {})
                        details = detail.get('details', []) if isinstance(detail, dict) else []
                        if isinstance(details, list) and any(
                            isinstance(item, dict)
                            and item.get('@type') == 'type.googleapis.com/google.firebase.fcm.v1.FcmError'
                            and item.get('errorCode') == 'UNREGISTERED' for item in details
                        ):
                            code = 'recipient_unregistered'
                except (ValueError, TypeError, OSError, RecursionError):
                    pass
            error.close()
            raise FirebaseError(code) from None
        except (URLError, TimeoutError, OSError):
            code = 'auth_unconfirmed' if authenticating else 'send_unconfirmed'
            raise FirebaseError(code) from None
        except (ValueError, RecursionError):
            raise FirebaseError('invalid_response') from None

    @sensitive_variables()
    def _refresh_request(self, url, method='GET', body=None, headers=None, **kwargs):
        if url != TOKEN_URL or method != 'POST' or not isinstance(body, bytes):
            raise FirebaseError('auth_endpoint_rejected')
        raw, payload = self._post(url, body, headers or {}, authenticating=True)
        token = payload.get('access_token')
        if (not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9._~+/-]{20,8192}=*', token)
                or type(payload.get('expires_in')) is not int
                or not 300 <= payload['expires_in'] <= 3600
                or not isinstance(payload.get('token_type'), str)
                or payload.get('token_type', '').lower() != 'bearer'):
            raise FirebaseError('invalid_response')
        # The documented google-auth transport response interface (status/headers/data).
        class TokenResponse:
            status = 200
            headers = {'content-type': 'application/json'}
            data = raw
        return TokenResponse()

    @sensitive_variables()
    def check_credentials(self):
        """OAuth only. Does not send a message or prove permission to send one."""
        self._access_token()
        return {'authenticated': True, 'message_sent': False}

    @sensitive_variables()
    def _access_token(self):
        if not self._lock.acquire(timeout=TIMEOUT):
            raise FirebaseError('auth_unconfirmed')
        try:
            if not self._credentials.valid:
                try:
                    self._credentials.refresh(self._refresh_request)
                except (GoogleAuthError, ValueError, TypeError, KeyError):
                    raise FirebaseError('auth_unconfirmed') from None
            return self._credentials.token
        finally:
            self._lock.release()

    @sensitive_variables()
    def _send_message(self, fid, message, *, validate_only):
        if not isinstance(fid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{22}', fid):
            raise FirebaseError('invalid_recipient')
        token = self._access_token()
        message = {**message, 'fid': fid}
        _, payload = self._post(
            f'https://fcm.googleapis.com/v1/projects/{self._project}/messages:send',
            json.dumps({'validate_only': validate_only, 'message': message}).encode('utf-8'),
            {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json',
             'Accept': 'application/json'})
        name = payload.get('name')
        prefix = f'projects/{self._project}/messages/'
        if (not isinstance(name, str) or not name.startswith(prefix) or len(name) <= len(prefix)
                or len(name) > 512 or any(ord(c) < 33 or ord(c) > 126 for c in name)):
            raise FirebaseError('invalid_response')
        return {'accepted': True, 'validation_only': validate_only}

    @sensitive_variables()
    def validate_destination(self, fid):
        """Provider validation; never deliver a notification."""
        return self._notice_signal(fid, validate_only=True)

    @sensitive_variables()
    def _notice_signal(self, fid, *, validate_only, event_key=None, urgent=False):
        message = {
            'notification': {'title': 'Club Ayüwn', 'body': 'Tienes un aviso para consultar.'},
            'android': {'restricted_package_name': PACKAGE, 'ttl': '300s',
                        'notification': {'visibility': 'PRIVATE'}},
        }
        if event_key is not None:
            if not isinstance(event_key, str) or not re.fullmatch(r'[a-f0-9]{32}', event_key) or type(urgent) is not bool:
                raise FirebaseError('invalid_message_key')
            message['android'].update(collapse_key=event_key, priority='high' if urgent else 'normal')
            message['android']['notification']['tag'] = event_key
            message['data'] = {'type': 'club_notice', 'delivery_id': str(UUID(hex=event_key))}
        return self._send_message(fid, message, validate_only=validate_only)

    @sensitive_variables()
    def send_binding_challenge(self, fid, request_id, nonce):
        if not isinstance(request_id, UUID) or not isinstance(nonce, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', nonce):
            raise FirebaseError('invalid_challenge')
        return self._send_message(fid, {
            'data': {'type': 'device_binding', 'request_id': str(request_id), 'nonce': nonce},
            'android': {'restricted_package_name': PACKAGE, 'ttl': '120s'},
        }, validate_only=False)

    @sensitive_variables()
    def send_notice_signal(self, fid, *, event_key=None, urgent=False):
        """Internal transport only. Caller must establish current authorization first."""
        return self._notice_signal(fid, validate_only=False, event_key=event_key, urgent=urgent)
