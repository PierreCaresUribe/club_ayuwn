"""GitHub client: fixed HTTPS destination, signed bounded requests, no Firebase key."""
import hashlib
import hmac
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

PATH = '/api/jobs/notificaciones/'
URL = 'https://club-ayuwn.onrender.com' + PATH
COUNTERS = ('waiting', 'checked', 'accepted', 'pending', 'failed', 'suppressed', 'superseded')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def run(mode, key, *, opener=None, sleep=time.sleep):
    if mode not in ('simulation', 'apply') or len(key.encode()) < 32:
        raise ValueError('Configuración incompleta.')
    opener = opener or build_opener(NoRedirect())
    body = json.dumps({'mode': mode}, separators=(',', ':')).encode()
    for attempt in range(3):
        stamp = str(int(time.time()))
        message = b'club-notice-push-v1\nPOST\n' + PATH.encode() + b'\n' + stamp.encode() + b'\n' + body
        signed = hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
        request = Request(URL, data=body, method='POST', headers={
            'Content-Type': 'application/json', 'X-Club-Timestamp': stamp, 'X-Club-Signature': signed})
        try:
            with opener.open(request, timeout=100) as response:
                if response.status != 200:
                    raise ValueError('Respuesta no válida.')
                raw = response.read(4097)
                if len(raw) > 4096:
                    raise ValueError('Respuesta no válida.')
                data = json.loads(raw)
            if (not isinstance(data, dict) or data.get('mode') != mode
                    or not all(type(data.get(k)) is int and data[k] >= 0 for k in COUNTERS)
                    or data['checked'] > 2
                    or sum(data[k] for k in COUNTERS[2:]) != data['checked']):
                raise ValueError('Respuesta no válida.')
            return {'mode': mode, **{k: data[k] for k in COUNTERS}}
        except HTTPError as error:
            code = error.code
            error.close()
            if code not in (502, 504) or attempt == 2:
                raise ValueError('No se confirmó la tarea de notificaciones.') from None
        except (URLError, TimeoutError):
            if attempt == 2:
                raise ValueError('No se confirmó la tarea de notificaciones.') from None
        sleep(15)


if __name__ == '__main__':
    try:
        result = run(os.environ.get('NOTICE_PUSH_MODE', 'simulation'), os.environ.get('NOTICE_PUSH_JOB_SECRET', ''))
        print(json.dumps(result))
        if result['failed']:
            sys.exit(1)
    except (ValueError, KeyError, TypeError, OSError):
        print('No se confirmó el proceso de notificaciones. Revisar configuración.', file=sys.stderr)
        sys.exit(1)
