from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase
from rest_framework.test import APIClient

from .charge_cancellations import cancel_charge
from .flow_client import FlowError
from .models import ChargeCancellation, FlowOrder, MonthlyCharge, PaymentCredit
from .tests_bank_transfers import TransferFixtures


class CancellationFixtures(TransferFixtures):
    def cancellation(self, *, person=None, kind='monthly', identifier=None, data=None):
        return self.client_for(person or self.root).post(
            f'/api/cobros/{kind}/{identifier or self.charge_id}/anular/',
            data if data is not None else self.cancel_data(), format='json', secure=True)

    def cancel_data(self, **changes):
        return {'request_id':str(uuid4()), 'reason':'Cobro emitido por error; revisión administrativa.', **changes}

    def closed_order(self):
        self.create(); order=FlowOrder.objects.get(); self.gateway.status=3; self.verify(order)
        return order


class CancellationTests(CancellationFixtures, TestCase):
    def setUp(self): self.prepare_payments()

    def test_cancel_preserves_issued_snapshot_with_actor_server_date_and_one_audit(self):
        before=MonthlyCharge.objects.values().get(pk=self.charge_id)
        result=self.cancellation(); self.assertEqual(result.status_code,201)
        receipt=ChargeCancellation.objects.get()
        self.assertEqual((receipt.actor,receipt.reason),(self.root,self.cancel_data()['reason']))
        self.assertEqual(MonthlyCharge.objects.values().get(pk=self.charge_id),before)
        row=self.client_for(self.root).get('/api/mensualidades/',secure=True).data['results'][0]
        self.assertEqual((row['status'],row['status_name'],row['payable'],row['can_cancel']),('cancelled','Anulada',False,False))
        self.assertEqual(row['cancellation']['actor_name'],'Administración')
        self.assertFalse(PaymentCredit.objects.exists()); self.assertFalse(self.gateway.calls)

    def test_extraordinary_cancel_removes_current_and_future_amounts_without_deleting_concepts(self):
        extra=self.extra()
        self.assertEqual(self.cancellation(kind='extraordinary',identifier=extra.pk).status_code,201)
        self.cancellation()
        response=self.client_for(self.guardian).get('/api/mensualidades/',secure=True)
        self.assertEqual(response.data['summary'],{'payable_amount':0,'overdue_amount':0,'scheduled_amount':0})
        self.assertEqual(len(response.data['results']),2)
        for row in response.data['results']:
            self.assertEqual((row['status'],row['payable'],row['can_pay_online']),('cancelled',False,False))
            self.assertNotIn('reason',row); self.assertNotIn('cancellation',row)

    def test_only_active_superadmin_can_cancel_and_identity_is_server_selected(self):
        for person in (self.guardian,self.teacher,self.other):
            self.assertEqual(self.cancellation(person=person).status_code,403)
        self.assertEqual(APIClient().post(f'/api/cobros/monthly/{self.charge_id}/anular/',self.cancel_data(),format='json',secure=True).status_code,401)
        for data in (self.cancel_data(actor_id=self.root.pk),self.cancel_data(reason='   '),self.cancel_data(reason='x'*301),{'reason':'Error'}):
            self.assertEqual(self.cancellation(data=data).status_code,400)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_receipt_retry_is_idempotent_and_changed_payload_or_second_receipt_conflicts(self):
        data=self.cancel_data(); first=self.cancellation(data=data); second=self.cancellation(data=data)
        self.assertEqual((first.status_code,second.status_code),(201,200))
        self.assertEqual(first.data['cancellation']['id'],second.data['cancellation']['id'])
        self.assertEqual(self.cancellation(data={**data,'reason':'Otro motivo'}).status_code,409)
        self.assertEqual(self.cancellation().status_code,409)
        self.assertEqual(ChargeCancellation.objects.count(),1)

    def test_transfer_or_flow_payment_prevents_cancellation_without_financial_changes(self):
        self.legacy_transfer(); self.assertEqual(self.cancellation().status_code,409)
        self.assertEqual(PaymentCredit.objects.count(),1); self.assertFalse(ChargeCancellation.objects.exists())

    def test_every_open_or_paid_or_excess_state_prevents_cancel_without_provider_http(self):
        self.create(); order=FlowOrder.objects.get()
        for state in ('creating','unknown','pending','review','paid','excess'):
            FlowOrder.objects.filter(pk=order.pk).update(state=state)
            self.assertEqual(self.cancellation().status_code,409)
        self.assertFalse(ChargeCancellation.objects.exists()); self.assertFalse(self.gateway.queries)

    def test_final_failure_is_freshly_verified_before_cancellation(self):
        self.closed_order(); before=len(self.gateway.queries)
        self.assertEqual(self.cancellation().status_code,201)
        self.assertEqual(len(self.gateway.queries),before+1)

    def test_provider_unavailable_or_mismatch_never_authorizes_cancellation(self):
        order=self.closed_order(); self.gateway.status_error=FlowError('connection_unconfirmed')
        self.assertEqual(self.cancellation().status_code,409)
        self.assertFalse(ChargeCancellation.objects.exists())
        order.refresh_from_db(); self.assertEqual(order.state,'review')
        self.assertEqual(self.transfer().status_code,410)
        self.gateway.status_error=None; self.gateway.status=2; self.gateway.overrides={'amount':1}
        self.assertEqual(self.cancellation().status_code,409)
        order.refresh_from_db(); self.assertEqual(order.state,'review')
        self.assertFalse(PaymentCredit.objects.exists())

    def test_cancelled_monthly_charge_is_not_reissued_and_keeps_its_original_period(self):
        self.cancellation()
        preview=self.preview()
        self.assertFalse(preview.data['can_issue'])
        self.assertEqual(MonthlyCharge.objects.count(),1)

    def test_confirmed_creation_rejection_without_provider_order_allows_cancel_without_new_order(self):
        from .flow_payments import EMAIL_REJECTION
        self.gateway.error=FlowError(EMAIL_REJECTION)
        self.create()
        self.assertEqual(FlowOrder.objects.get().state,'rejected')
        self.verify(person=self.root)
        self.assertEqual(self.cancellation().status_code,201)
        self.assertFalse(self.gateway.queries); self.assertFalse(PaymentCredit.objects.exists())

    def test_pending_or_paid_provider_response_overrides_old_terminal_result_and_blocks_cancel(self):
        order=self.closed_order(); self.gateway.status=1
        self.assertEqual(self.cancellation().status_code,409)
        order.refresh_from_db(); self.assertEqual(order.state,'pending')
        self.gateway.status=3; self.verify(order); self.gateway.status=2
        self.assertEqual(self.cancellation().status_code,409)
        self.assertEqual(PaymentCredit.objects.count(),1); self.assertFalse(ChargeCancellation.objects.exists())

    def test_cancellation_blocks_transfer_preview_confirmation_and_new_flow_order(self):
        self.cancellation()
        path=f'/api/cobros/monthly/{self.charge_id}/transferencia/'
        self.assertEqual(self.client_for(self.root).get(path,secure=True).status_code,410)
        self.assertEqual(self.transfer().status_code,410); self.assertEqual(self.create().status_code,409)
        self.assertFalse(self.gateway.calls); self.assertFalse(PaymentCredit.objects.exists())

    def test_late_real_provider_payment_is_preserved_as_excess_without_credit_or_reopening_debt(self):
        order=self.closed_order(); self.cancellation(); self.gateway.status=2
        self.assertEqual(self.verify(order).data['order']['state'],'excess')
        self.assertEqual(ChargeCancellation.objects.count(),1); self.assertFalse(PaymentCredit.objects.exists())

    def test_new_order_during_provider_check_prevents_cancellation(self):
        self.closed_order(); original=self.gateway.payment_status
        def response(*args,**kwargs):
            result=original(*args,**kwargs)
            self.create(request_id=uuid4())
            return result
        with patch.object(self.gateway,'payment_status',side_effect=response):
            self.assertEqual(self.cancellation().status_code,409)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_role_revoked_during_verification_prevents_final_write(self):
        self.closed_order(); original=self.gateway.payment_status
        def response(*args,**kwargs):
            result=original(*args,**kwargs)
            type(self.root).objects.filter(pk=self.root.pk).update(is_active=False)
            return result
        with patch.object(self.gateway,'payment_status',side_effect=response):
            self.assertEqual(self.cancellation().status_code,403)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_failed_audit_write_rolls_back_without_modifying_charge(self):
        before=MonthlyCharge.objects.values().get(pk=self.charge_id)
        with patch('club.charge_cancellations.ChargeCancellation.objects.create',side_effect=RuntimeError('test')):
            with self.assertRaises(RuntimeError): cancel_charge(self.root,'monthly',self.charge_id,self.cancel_data())
        self.assertEqual(MonthlyCharge.objects.values().get(pk=self.charge_id),before)
        self.assertFalse(ChargeCancellation.objects.exists())


class CancellationConcurrencyTests(CancellationFixtures, TransactionTestCase):
    def setUp(self): self.prepare_payments()

    def race(self, first, second):
        barrier=Barrier(2)
        def execute(action):
            close_old_connections()
            try: barrier.wait(timeout=10); return action().status_code
            finally: close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            left=pool.submit(execute,first); right=pool.submit(execute,second)
            return left.result(timeout=30),right.result(timeout=30)

    def test_retired_transfer_cannot_create_credit_while_cancelling(self):
        codes=self.race(self.cancellation,self.transfer)
        self.assertEqual(sorted(codes),[201,410])
        self.assertEqual(ChargeCancellation.objects.count(),1)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_new_flow_order_and_cancellation_cannot_both_succeed(self):
        codes=self.race(self.cancellation,self.create)
        self.assertEqual(sorted(codes),[201,409])
        self.assertFalse(ChargeCancellation.objects.exists() and FlowOrder.objects.exists())

    def test_same_receipt_concurrently_creates_one_cancellation(self):
        data=self.cancel_data()
        codes=self.race(lambda:self.cancellation(data=data),lambda:self.cancellation(data=data))
        self.assertEqual(sorted(codes),[200,201]); self.assertEqual(ChargeCancellation.objects.count(),1)

    def test_no_financial_transaction_spans_final_state_provider_revalidation(self):
        self.closed_order(); original=self.gateway.payment_status
        def response(*args,**kwargs):
            self.assertFalse(connection.in_atomic_block); return original(*args,**kwargs)
        with patch.object(self.gateway,'payment_status',side_effect=response):
            self.assertEqual(self.cancellation().status_code,201)
