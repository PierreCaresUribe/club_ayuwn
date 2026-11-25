import importlib.util
import io
import json
import time
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from urllib.error import URLError

from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from .flow_client import FlowError
from .flow_recheck_job import JOB_PATH, signature, claim
from .models import FlowOrder, FlowOrderEvent, FlowRecheckRun, PaymentCredit
from .monthly_job import signature as monthly_signature
from .tests_flow_payments import PaymentFixtures

KEY='independent-scheduler-secret-for-synthetic-tests-12345'


class Fixtures(PaymentFixtures):
    def prepare_job(self):
        self.prepare_payments()
        context=override_settings(MONTHLY_JOB_SECRET=KEY,MONTHLY_JOB_ACTOR=self.root.username,
                                  FLOW_RECHECK_JOB_ENABLED=True)
        context.enable();self.addCleanup(context.disable)

    def pending(self):
        self.create();row=FlowOrder.objects.get()
        old=timezone.now()-timedelta(minutes=20)
        FlowOrder.objects.filter(pk=row.pk).update(created_at=old)
        FlowOrderEvent.objects.filter(order=row).update(created_at=old)
        return row

    def job(self,mode='simulation',*,identifier=None,data=None,key=KEY,secure=True,stamp=None,
            signer=signature,path=JOB_PATH):
        body=json.dumps(data if data is not None else {'mode':mode,'run_id':str(identifier or uuid4())}).encode()
        stamp=stamp or str(int(time.time()))
        return APIClient().post(path,body,content_type='application/json',secure=secure,
            HTTP_X_CLUB_TIMESTAMP=stamp,HTTP_X_CLUB_SIGNATURE=signer(key,stamp,body))


class RecheckTests(Fixtures,TestCase):
    def setUp(self):self.prepare_job()

    def test_simulation_is_readonly_and_has_only_counts(self):
        self.pending();before=FlowOrderEvent.objects.count()
        result=self.job()
        self.assertEqual(result.status_code,200);self.assertEqual(result.data['eligible'],1)
        self.assertEqual(result.data['checked'],0);self.assertFalse(FlowRecheckRun.objects.exists())
        self.assertEqual(FlowOrderEvent.objects.count(),before);self.assertFalse(self.gateway.queries)
        self.assertNotIn(self.student.display_name,str(result.data));self.assertNotIn('order_id',result.data)

    def test_apply_verifies_existing_order_without_creating_a_second_order(self):
        row=self.pending();self.gateway.status=2
        result=self.job('apply')
        self.assertEqual(result.status_code,200)
        self.assertEqual((result.data['checked'],result.data['confirmed'],result.data['paid']),(1,1,1))
        self.assertEqual(PaymentCredit.objects.count(),1);self.assertEqual(FlowOrder.objects.count(),1)
        self.assertEqual(len(self.gateway.calls),1)
        run=FlowRecheckRun.objects.get();self.assertEqual(run.status,'done');self.assertEqual(run.actor,self.root)
        event=row.events.get(action='scheduled_recheck');self.assertIn(f'a:{self.root.pk}:',event.code)

    def test_replay_of_same_receipt_never_requeries_provider_and_survives_disable(self):
        self.pending();identifier=uuid4()
        first=self.job('apply',identifier=identifier)
        with override_settings(FLOW_RECHECK_JOB_ENABLED=False):second=self.job('apply',identifier=identifier)
        self.assertEqual(second.status_code,200);self.assertEqual(first.data,second.data)
        self.assertEqual(len(self.gateway.queries),1);self.assertEqual(FlowRecheckRun.objects.count(),1)
        self.assertEqual(self.job('probe',identifier=identifier).status_code,400)

    def test_started_receipt_reports_running_without_starting_another_lookup(self):
        self.pending();identifier=uuid4();run,row=claim('apply',identifier)
        self.assertIsNotNone(row)
        self.assertEqual(self.job('apply',identifier=identifier).status_code,409)
        self.assertFalse(self.gateway.queries);self.assertEqual(FlowRecheckRun.objects.count(),1)

    def test_cooldown_and_final_states_are_not_automatically_processed(self):
        self.create()
        self.assertEqual(self.job('apply').data['checked'],0)
        old=timezone.now()-timedelta(hours=1)
        FlowOrderEvent.objects.all().update(created_at=old)
        for state in ('paid','excess','rejected','cancelled'):
            FlowOrder.objects.all().update(state=state)
            self.assertEqual(self.job('apply').data['checked'],0)
        self.assertFalse(self.gateway.queries)

    def test_failed_lookup_keeps_order_uncertain_and_retry_uses_cooldown(self):
        row=self.pending();self.gateway.status_error=FlowError('connection_unconfirmed')
        first=self.job('apply');self.assertEqual(first.data['unconfirmed'],1)
        row.refresh_from_db();self.assertEqual(row.state,'pending');self.assertTrue(row.active)
        self.assertEqual(self.job('apply').data['checked'],0);self.assertFalse(PaymentCredit.objects.exists())

    def test_local_expiry_does_not_assume_provider_cancelled(self):
        row=self.pending();FlowOrder.objects.filter(pk=row.pk).update(expires_at=timezone.now()-timedelta(days=1))
        result=self.job('apply');row.refresh_from_db()
        self.assertEqual(result.data['confirmed'],1);self.assertEqual(row.state,'pending')
        self.assertFalse(PaymentCredit.objects.exists())

    def test_provider_rejection_is_recorded_but_mismatch_requires_review(self):
        row=self.pending();self.gateway.overrides={'amount':1};self.gateway.status=2
        result=self.job('apply');row.refresh_from_db()
        self.assertEqual(row.state,'review');self.assertEqual(result.data['review'],1)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_probe_uses_only_a_previously_credited_payment_and_never_adds_credit(self):
        row=self.pending();self.gateway.status=2;self.verify(row)
        with override_settings(FLOW_RECHECK_JOB_ENABLED=False,FLOW_ENABLED=False):
            result=self.job('probe')
        self.assertEqual((result.data['checked'],result.data['confirmed']),(1,1))
        self.assertEqual(PaymentCredit.objects.count(),1);self.assertEqual(len(self.gateway.calls),1)
        self.assertTrue(row.events.filter(action='scheduled_probe').exists())

    def test_probe_without_reference_does_not_touch_pending_order(self):
        self.pending();result=self.job('probe')
        self.assertEqual(result.data['checked'],0);self.assertFalse(self.gateway.queries)

    def test_signed_modes_inputs_and_actor_are_strict(self):
        for data in ({'mode':'apply'},{'mode':'apply','run_id':str(uuid4()),'order_id':str(uuid4())},
                     {'mode':'refund'},{'mode':'simulation','actor':'admin_demo'}):
            self.assertEqual(self.job(data=data).status_code,400)
        with override_settings(FLOW_RECHECK_JOB_ENABLED=False):
            self.assertEqual(self.job('apply').status_code,503)
            self.assertEqual(self.job('simulation').status_code,200)
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(self.job().status_code,503)

    def test_signature_https_clock_and_cross_job_replay_are_rejected(self):
        self.assertEqual(self.job(key='wrong-scheduler-key-which-is-long-enough').status_code,403)
        self.assertEqual(self.job(secure=False).status_code,403)
        for delta in (-900,900):self.assertEqual(self.job(stamp=str(int(time.time())+delta)).status_code,403)
        self.assertEqual(self.job(signer=monthly_signature).status_code,403)
        self.assertEqual(self.job(path='/api/jobs/mensualidades/').status_code,403)
        with override_settings(MONTHLY_JOB_SECRET=''):
            self.assertEqual(self.job().status_code,503)
        self.assertFalse(FlowRecheckRun.objects.exists())

    def test_pending_without_checkout_token_is_reconciled_by_commerce_reference(self):
        row=self.pending();FlowOrder.objects.filter(pk=row.pk).update(state='unknown',flow_id=None,token=None,checkout_url='')
        self.gateway.status=2
        self.assertEqual(self.job('apply').data['paid'],1)
        self.assertEqual(self.gateway.queries[-1],(str(row.pk),None))
        self.assertEqual(PaymentCredit.objects.count(),1)


class RecheckTransactionTests(Fixtures,TransactionTestCase):
    def setUp(self):self.prepare_job()

    def test_durable_claim_is_visible_and_no_transaction_spans_provider_http(self):
        self.pending();self.gateway.status=2
        original=self.gateway.payment_status
        def check(*args,**kwargs):
            self.assertFalse(connection.in_atomic_block)
            reader=connection.copy(alias='scheduler-receipt-probe')
            try:
                with reader.cursor() as cursor:
                    cursor.execute("SELECT count(*) FROM club_flowrecheckrun WHERE status='started'")
                    self.assertEqual(cursor.fetchone()[0],1)
            finally:reader.close()
            return original(*args,**kwargs)
        with patch.object(self.gateway,'payment_status',side_effect=check):
            self.assertEqual(self.job('apply').data['paid'],1)


def runner_module():
    spec=importlib.util.spec_from_file_location('flow_recheck_runner',Path(__file__).resolve().parents[1]/'run_flow_recheck.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


class RunnerTests(SimpleTestCase):
    def response(self,mode,**values):
        from .flow_recheck_job import counters
        data={**counters(mode),**values}
        class Response:
            status=200
            def __enter__(self):return self
            def __exit__(self,*args):return None
            def read(self,limit):return json.dumps(data).encode()
        return Response()

    def test_lost_response_reuses_identical_body_and_signature_is_not_monthly(self):
        module=runner_module();requests=[]
        def send(request,timeout):
            requests.append(request)
            if len(requests)==1:raise URLError('synthetic network loss')
            return self.response('apply',checked=1,confirmed=1)
        opener=type('Opener',(),{'open':staticmethod(send)})()
        module.call('apply',KEY,opener=opener,sleep=lambda _:None)
        self.assertEqual(requests[0].data,requests[1].data)
        stamp=requests[-1].get_header('X-club-timestamp')
        self.assertEqual(requests[-1].get_header('X-club-signature'),signature(KEY,stamp,requests[-1].data))
        self.assertNotEqual(signature(KEY,stamp,requests[-1].data),monthly_signature(KEY,stamp,requests[-1].data))

    def test_apply_is_bounded_to_three_checks(self):
        module=runner_module();requests=[]
        def send(request,timeout):
            requests.append(request);return self.response('apply',checked=1,confirmed=1)
        result=module.run('apply',KEY,opener=type('Opener',(),{'open':staticmethod(send)})())
        self.assertEqual(len(requests),3);self.assertEqual(result['checked'],3)
        self.assertEqual(len({json.loads(r.data)['run_id'] for r in requests}),3)

    def test_quiet_run_performs_functional_probe_without_claiming_new_payment(self):
        module=runner_module();modes=[]
        def send(request,timeout):
            mode=json.loads(request.data)['mode'];modes.append(mode)
            return self.response(mode,**({'checked':1,'confirmed':1,'paid':1} if mode=='probe' else {}))
        result=module.run('apply',KEY,opener=type('Opener',(),{'open':staticmethod(send)})())
        self.assertEqual(modes,['apply','probe']);self.assertEqual(result['checked'],0)
        self.assertEqual(result['probe'],'confirmed');self.assertEqual(result['paid'],0)

    def test_malformed_or_unbounded_response_is_rejected(self):
        module=runner_module()
        for bad in ({'checked':2,'confirmed':2},{'confirmed':True},{'unconfirmed':-1}):
            response=self.response('probe',**bad)
            with self.assertRaises(ValueError):
                module.run('probe',KEY,opener=type('Opener',(),{'open':lambda *args,**kwargs:response})())
