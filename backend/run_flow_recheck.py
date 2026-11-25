"""Bounded GitHub runner client; only signed backend calls, never merchant keys."""
import hashlib
import hmac
import json
import os
import sys
import time
from uuid import uuid4
from urllib.error import HTTPError,URLError
from urllib.request import HTTPRedirectHandler,Request,build_opener

PATH='/api/jobs/flow-reconsulta/'
URL='https://club-ayuwn.onrender.com'+PATH
COUNTERS=('eligible','checked','confirmed','unconfirmed','paid','review')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def call(mode,key,*,opener,sleep=time.sleep):
    body=json.dumps({'mode':mode,'run_id':str(uuid4())},separators=(',',':')).encode()
    for attempt in range(3):
        stamp=str(int(time.time()))
        message=b'club-flow-recheck-v1\nPOST\n'+PATH.encode()+b'\n'+stamp.encode()+b'\n'+body
        signed=hmac.new(key.encode(),message,hashlib.sha256).hexdigest()
        request=Request(URL,data=body,method='POST',headers={'Content-Type':'application/json',
            'X-Club-Timestamp':stamp,'X-Club-Signature':signed})
        try:
            with opener.open(request,timeout=100) as response:
                if response.status!=200:raise ValueError('Respuesta no válida.')
                raw=response.read(8193)
                if len(raw)>8192:raise ValueError('Respuesta no válida.')
                data=json.loads(raw)
            if (not isinstance(data,dict) or data.get('mode')!=mode or
                    not all(type(data.get(k)) is int and data[k]>=0 for k in COUNTERS) or
                    data['checked']>1 or data['confirmed']+data['unconfirmed']!=data['checked'] or
                    data['paid']>data['confirmed'] or data['review']>data['checked']):
                raise ValueError('Respuesta no válida.')
            return {'mode':mode,**{k:data[k] for k in COUNTERS}}
        except HTTPError as error:
            if error.code not in (409,502,504) or attempt==2:
                raise ValueError(f'Tarea HTTP {error.code}; revisar configuración o ejecución.') from None
        except (URLError,TimeoutError):
            if attempt==2:raise ValueError('No se confirmó la tarea.') from None
        # Retain exactly the same durable run ID after an uncertain response.
        sleep(15)


def run(mode,key,*,opener=None,sleep=time.sleep):
    if mode not in ('simulation','apply','probe') or len(key.encode())<32:
        raise ValueError('Configuración incompleta.')
    opener=opener or build_opener(NoRedirect())
    if mode!='apply':return call(mode,key,opener=opener,sleep=sleep)
    result={'mode':mode,**{k:0 for k in COUNTERS},'probe':'not_needed'}
    for _ in range(3):
        item=call('apply',key,opener=opener,sleep=sleep)
        result['eligible']=max(result['eligible'],item['eligible'])
        for key_name in COUNTERS[1:]:result[key_name]+=item[key_name]
        if item['unconfirmed'] or not item['checked']:break
    if result['checked']==0:
        probe=call('probe',key,opener=opener,sleep=sleep)
        result['probe']='confirmed' if probe['confirmed'] else 'unconfirmed' if probe['checked'] else 'no_reference'
    return result


if __name__=='__main__':
    try:
        result=run(os.environ.get('FLOW_RECHECK_MODE','simulation'),os.environ.get('FLOW_RECHECK_JOB_SECRET',''))
        print(json.dumps(result))
        if result['unconfirmed'] or result.get('probe')=='unconfirmed':sys.exit(1)
    except (ValueError,KeyError,TypeError,OSError):
        print('No se confirmó la reconsulta. Revisar tarea y panel de Flow.',file=sys.stderr)
        sys.exit(1)
