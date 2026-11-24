"""GitHub runner client. TLS verified; no redirects, SQL credentials or printed secrets."""
import hashlib
import hmac
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

URL = 'https://club-ayuwn.onrender.com/api/jobs/mensualidades/'
COUNTERS = ('issued', 'eligible', 'existing', 'review', 'failed')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def run(mode, key, *, opener=None, sleep=time.sleep):
    if mode not in ('simulation', 'apply') or len(key.encode()) < 32:
        raise ValueError('Configuración de tarea incompleta.')
    opener = opener or build_opener(NoRedirect())
    body = json.dumps({'mode': mode}, separators=(',', ':')).encode()
    for attempt in range(3):
        timestamp = str(int(time.time()))
        message = b'club-monthly-v1\nPOST\n/api/jobs/mensualidades/\n' + timestamp.encode() + b'\n' + body
        signature = hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
        request = Request(URL, data=body, method='POST', headers={
            'Content-Type': 'application/json', 'X-Club-Timestamp': timestamp,
            'X-Club-Signature': signature,
        })
        try:
            with opener.open(request, timeout=100) as response:
                result = json.loads(response.read(8192))
            if result.get('mode') != mode or not all(type(result.get(k)) is int and result[k] >= 0 for k in COUNTERS):
                raise ValueError('Respuesta de tarea inválida.')
            if result['failed']:
                raise ValueError('La tarea requiere revisión.')
            return {k: result[k] for k in ('mode', 'month', *COUNTERS)}
        except HTTPError as error:
            if error.code not in (409, 502, 503, 504) or attempt == 2:
                raise ValueError(f'La tarea respondió HTTP {error.code}; revisar configuración o estado.') from None
        except (URLError, TimeoutError):
            if attempt == 2:
                raise ValueError('No se pudo confirmar la tarea; revisar su próxima ejecución.') from None
        sleep(20)


if __name__ == '__main__':
    try:
        print(json.dumps(run(os.environ.get('MONTHLY_JOB_MODE', 'simulation'),
                             os.environ.get('MONTHLY_JOB_SECRET', ''))))
    except (ValueError, KeyError):
        print('No se confirmó la emisión. Revisar el estado y la configuración de la tarea.', file=sys.stderr)
        sys.exit(1)
