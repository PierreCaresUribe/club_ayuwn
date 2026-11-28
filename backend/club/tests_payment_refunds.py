from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections, transaction, IntegrityError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from config.time_display import club_timezone
from .models import PaymentCredit, PaymentRefund, PaymentRefundEvent, FlowOrder, Guardianship
from .payment_refunds import record_refund, RefundInput
from .tests_bank_transfers import TransferFixtures


class RefundFixtures(TransferFixtures):
    def prepare_refunds(self):
        self.prepare_payments(); self.create(); self.gateway.status=2; self.verify()
        self.order=FlowOrder.objects.get()

    def body(self, **changes):
        return {'request_id':str(uuid4()), 'amount':10000, 'expected_refunded_amount':0,
            'reference':'123456', 'refunded_on':timezone.localdate(timezone=club_timezone()).isoformat(),
            'reason':'Devolución comprobada en Flow por Administración.', 'verified_completed':True, **changes}

    def refund(self, *, person=None, identifier=None, body=None):
        return self.client_for(person or self.root).post(
            f'/api/pagos/flow/{identifier or self.order.pk}/devoluciones/',
            self.body() if body is None else body,format='json',secure=True)

    def listing(self,person=None,identifier=None,**query):
        return self.client_for(person or self.root).get(
            f'/api/pagos/flow/{identifier or self.order.pk}/devoluciones/',query,secure=True)


class PaymentRefundTests(RefundFixtures,TestCase):
    def setUp(self):self.prepare_refunds()

    def test_partial_then_total_preserves_original_payment_and_audits_each_operation(self):
        original=PaymentCredit.objects.values().get(); order=FlowOrder.objects.values().get()
        self.assertEqual(self.refund().status_code,201)
        self.assertEqual(self.refund(body=self.body(amount=20000,expected_refunded_amount=10000,reference='123457')).status_code,201)
        self.assertEqual(PaymentCredit.objects.values().get(),original)
        self.assertEqual(FlowOrder.objects.values().get(),order)
        self.assertEqual(PaymentRefundEvent.objects.count(),2)
        self.assertTrue(all(row.actor==self.root and row.action=='recorded_completed' for row in PaymentRefundEvent.objects.all()))
        data=self.listing().data['payment']
        self.assertEqual(data['refund_summary'],{'refunded_amount':30000,'retained_amount':0,
            'refund_count':2,'status_name':'Devolución total registrada'})
        self.assertEqual(data['status'],'paid'); self.assertFalse(data['can_register_refund'])

    def test_full_refund_does_not_reopen_charge_or_permit_second_payment_cancel_or_correction(self):
        self.refund(body=self.body(amount=30000))
        row=self.client_for(self.guardian).get('/api/mensualidades/',secure=True).data['results'][0]
        self.assertEqual((row['status'],row['can_pay_online']),('paid',False))
        self.assertEqual(self.transfer().status_code,410)
        for action,body in [('anular',{'request_id':str(uuid4()),'reason':'Prueba'}),
            ('corregir',{'request_id':str(uuid4()),'expected_amount':30000,'amount':20000,'reason':'Prueba'})]:
            response=self.client_for(self.root).post(f'/api/cobros/monthly/{self.charge_id}/{action}/',body,format='json',secure=True)
            self.assertEqual(response.status_code,409)
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_replay_is_identical_and_changed_or_cross_payment_uuid_conflicts(self):
        body=self.body();first=self.refund(body=body);second=self.refund(body=body)
        self.assertEqual((first.status_code,second.status_code),(201,200))
        self.assertEqual(first.data['refund'],second.data['refund'])
        self.assertEqual(self.refund(body={**body,'reason':'Otro motivo'}).status_code,409)
        self.assertEqual(self.refund(identifier=uuid4(),body=body).status_code,409)
        self.assertEqual(PaymentRefund.objects.count(),1)

    def test_duplicates_normalized_across_payments_are_rejected(self):
        self.refund()
        extra=self.extra();self.create(kind='extraordinary',charge_id=extra.pk)
        second=FlowOrder.objects.exclude(pk=self.order.pk).get();self.verify(second)
        self.assertEqual(self.refund(identifier=second.pk,body=self.body(reference='000123456')).status_code,409)
        self.assertEqual(PaymentRefund.objects.count(),1)

    def test_total_budget_and_stale_summary_are_enforced(self):
        self.refund()
        self.assertEqual(self.refund(body=self.body(reference='2')).status_code,409)
        self.assertEqual(self.refund(body=self.body(reference='2',expected_refunded_amount=10000,amount=20001)).status_code,400)
        self.assertEqual(PaymentRefund.objects.count(),1)

    def test_no_gateway_calls_on_recording_or_reading(self):
        counts=(len(self.gateway.calls),len(self.gateway.queries))
        self.refund(); self.listing(); self.listing(person=self.guardian)
        self.assertEqual((len(self.gateway.calls),len(self.gateway.queries)),counts)

    def test_production_environment_is_derived_and_independent_of_sandbox_reference(self):
        self.refund()
        extra=self.extra(amount=351);self.create(kind='extraordinary',charge_id=extra.pk)
        order=FlowOrder.objects.exclude(pk=self.order.pk).get();self.verify(order)
        FlowOrder.objects.filter(pk=order.pk).update(environment='production',merchant_name='Comercio de prueba')
        result=self.refund(identifier=order.pk,body=self.body(amount=100))
        self.assertEqual(result.status_code,201);self.assertFalse(result.data['refund']['is_test'])
        self.assertEqual(PaymentRefund.objects.get(payment__order_id=order.pk).environment,'production')

    def test_only_active_root_may_record(self):
        for actor in (self.guardian,self.teacher,self.other):
            self.assertEqual(self.refund(person=actor).status_code,403)
        path=f'/api/pagos/flow/{self.order.pk}/devoluciones/'
        self.assertEqual(APIClient().post(path,self.body(),format='json',secure=True).status_code,401)
        serializer=RefundInput(data=self.body());self.assertTrue(serializer.is_valid())
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        from rest_framework.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):record_refund(self.root,self.order.pk,serializer.validated_data)
        self.assertFalse(PaymentRefund.objects.exists())

    def test_strict_fields_valid_amount_reference_dates_and_completed_confirmation_required(self):
        today=timezone.localdate(timezone=club_timezone())
        for changes in ({'amount':0},{'amount':-1},{'amount':True},{'amount':1.5},
            {'amount':30001},{'amount':'1000'},{'expected_refunded_amount':True},
            {'reason':' '},{'reason':'x'*301},{'reference':'https://flow.cl/x'},
            {'reference':'0'},{'reference':'x123'},{'refunded_on':(today+timedelta(days=1)).isoformat()},
            {'refunded_on':(today-timedelta(days=1)).isoformat()}, {'verified_completed':False},
            {'verified_completed':'true'},{'actor_id':self.root.pk},{'environment':'production'},
            {'token':'secret'},{'status':'refunded'}):
            with self.subTest(changes=changes):self.assertEqual(self.refund(body=self.body(**changes)).status_code,400)
        self.assertFalse(PaymentRefund.objects.exists())

    def test_pending_excess_unknown_or_nonexistent_payments_do_not_qualify(self):
        for state in ('pending','excess','unknown','review'):
            FlowOrder.objects.filter(pk=self.order.pk).update(state=state)
            self.assertEqual(self.refund().status_code,409)
        self.assertEqual(self.refund(identifier=uuid4()).status_code,404)
        self.assertFalse(PaymentRefund.objects.exists())

    def test_transfer_and_uncredited_orders_cannot_receive_flow_refund(self):
        extra=self.extra();self.legacy_transfer(kind='extraordinary',charge_id=extra.pk)
        other=self.extra(future=True)
        order=FlowOrder.objects.get();order.pk=uuid4();order.monthly_charge=None;order.extraordinary_charge=other
        order.request_id=uuid4();order.token='different';order.flow_id=2000;order.save(force_insert=True)
        self.assertEqual(self.refund(identifier=order.pk).status_code,404)

    def test_guardian_sees_amount_date_public_actor_but_no_private_reference_reason_or_secrets(self):
        self.refund()
        response=self.listing(person=self.guardian)
        self.assertEqual(response.status_code,200)
        row=response.data['results'][0]
        self.assertEqual((row['amount'],row['verification'],row['recorded_by_name']),(10000,'administrative','Administración'))
        for key in ('reference','reason','token','payload_digest','recorded_by_id','payer_email'):
            self.assertNotIn(key,str(response.data))
        admin=self.listing().data['results'][0]
        self.assertEqual(admin['reference'],'123456');self.assertIn('reason',admin)
        self.assertEqual(response['Cache-Control'],'no-store')

    def test_scope_rechecked_unrelated_guardian_teacher_and_revoked_faculty(self):
        self.refund()
        self.assertEqual(self.listing(person=self.other).status_code,404)
        self.assertEqual(self.listing(person=self.teacher).status_code,403)
        client=self.client_for(self.guardian);path=f'/api/pagos/flow/{self.order.pk}/devoluciones/'
        self.assertEqual(client.get(path,secure=True).status_code,200)
        Guardianship.objects.filter(pk=self.link.pk).update(can_pay=False)
        self.assertEqual(client.get(path,secure=True).status_code,404)

    def test_audit_failure_rolls_back_refund(self):
        with patch('club.payment_refunds.PaymentRefundEvent.objects.create',side_effect=RuntimeError('audit unavailable')):
            with self.assertRaises(RuntimeError):self.refund()
        self.assertFalse(PaymentRefund.objects.exists())

    def test_pagination_retains_every_refund_without_unbounded_history(self):
        for number in range(21):
            self.assertEqual(self.refund(body=self.body(amount=1,expected_refunded_amount=number,reference=str(number+1))).status_code,201)
        first=self.listing();second=self.listing(page=2)
        self.assertEqual((first.data['count'],len(first.data['results']),len(second.data['results'])),(21,20,1))
        self.assertEqual(len({row['id'] for row in first.data['results']+second.data['results']}),21)
        self.assertEqual(self.listing(injected='bad').status_code,400)

    def test_reference_and_request_uniqueness_enforced_in_database(self):
        self.refund();old=PaymentRefund.objects.get();old.pk=uuid4();old.request_id=uuid4()
        with self.assertRaises(IntegrityError),transaction.atomic():old.save(force_insert=True)


class PaymentRefundConcurrencyTests(RefundFixtures,TransactionTestCase):
    def setUp(self):self.prepare_refunds()
    def race(self,left,right):
        barrier=Barrier(2)
        def execute(action):
            close_old_connections()
            try:barrier.wait(timeout=10);return action().status_code
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(execute,left);b=pool.submit(execute,right)
            return sorted([a.result(timeout=30),b.result(timeout=30)])

    def test_concurrent_refunds_cannot_overrun_or_silently_merge_stale_total(self):
        self.assertEqual(self.race(lambda:self.refund(body=self.body(amount=20000,reference='1')),
            lambda:self.refund(body=self.body(amount=20000,reference='2'))),[201,409])
        self.assertEqual(PaymentRefund.objects.count(),1)

    def test_same_request_concurrently_creates_one_refund(self):
        body=self.body()
        self.assertEqual(self.race(lambda:self.refund(body=body),lambda:self.refund(body=body)),[200,201])
        self.assertEqual((PaymentRefund.objects.count(),PaymentRefundEvent.objects.count()),(1,1))
