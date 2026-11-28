from concurrent.futures import ThreadPoolExecutor
from copy import copy
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, transaction, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from config.time_display import club_timezone
from .charge_corrections import correct_charge
from .flow_client import FlowError
from .models import ChargeCancellation, MonthlyCharge, MonthlyChargeEvent, ExtraordinaryCharge, FlowOrder, PaymentCredit
from .tests_charge_cancellations import CancellationFixtures


class CorrectionFixtures(CancellationFixtures):
    def correction_body(self, **changes):
        return {'request_id':str(uuid4()), 'expected_amount':30000, 'amount':20000,
                'reason':'Monto autorizado corregido tras revisión.', **changes}

    def correction(self, *, person=None, kind='monthly', identifier=None, data=None):
        return self.client_for(person or self.root).post(
            f'/api/cobros/{kind}/{identifier or self.charge_id}/corregir/',
            self.correction_body() if data is None else data, format='json', secure=True)


class ChargeCorrectionTests(CorrectionFixtures, TestCase):
    def setUp(self): self.prepare_payments()

    def test_monthly_replacement_preserves_original_and_links_audits_atomically(self):
        before = MonthlyCharge.objects.values().get(pk=self.charge_id)
        tariff = MonthlyCharge.objects.get(pk=self.charge_id).tariff
        result = self.correction()
        self.assertEqual(result.status_code,201)
        self.assertEqual(MonthlyCharge.objects.values().get(pk=self.charge_id),before)
        replacement = MonthlyCharge.objects.get(correction_of_id=self.charge_id)
        self.assertEqual((replacement.amount,replacement.student_id,replacement.month), (20000,before['student_id'],before['month']))
        self.assertEqual(str(replacement.correction_root_id),self.charge_id)
        self.assertEqual((ChargeCancellation.objects.count(),MonthlyChargeEvent.objects.count()),(1,2))
        self.assertEqual(ChargeCancellation.objects.get().actor,self.root)
        self.assertEqual(replacement.issued_by,self.root)
        self.assertGreaterEqual(replacement.due_date,timezone.localdate(timezone=club_timezone())+timedelta(days=5))
        self.assertGreaterEqual(replacement.due_date,before['due_date'])
        tariff.refresh_from_db(); self.assertEqual(tariff.amount,30000)
        self.assertFalse(PaymentCredit.objects.exists()); self.assertEqual(self.gateway.calls,[])

    def test_guardian_counts_only_new_amount_and_sees_links_without_private_reason(self):
        self.correction()
        result=self.client_for(self.guardian).get('/api/mensualidades/',secure=True).data
        self.assertEqual(result['summary']['payable_amount'],20000)
        original=next(row for row in result['results'] if row['id']==self.charge_id)
        new=next(row for row in result['results'] if row['id']!=self.charge_id)
        self.assertEqual((original['status'],original['payable'],original['can_pay_online']),('cancelled',False,False))
        self.assertEqual(original['correction']['replacement_id'],new['id'])
        self.assertEqual(new['correction']['replaces_id'],self.charge_id)
        self.assertEqual(new['calculation_kind'],'corrected')
        for row in result['results']:
            self.assertNotIn('reason',row['correction'])

    def test_extraordinary_keeps_concept_period_and_collection_schedule(self):
        original=self.extra(future=True)
        result=self.correction(kind='extraordinary',identifier=original.pk)
        self.assertEqual(result.status_code,201)
        new=ExtraordinaryCharge.objects.get(correction_of=original)
        self.assertEqual((new.concept,new.concept_key,new.period,new.collection_month,new.timing),
                         (original.concept,original.concept_key,original.period,original.collection_month,original.timing))
        self.assertEqual(new.correction_root_id,original.pk)

    def test_retry_returns_same_receipt_and_changed_payload_or_other_request_conflicts(self):
        body=self.correction_body()
        first=self.correction(data=body); second=self.correction(data=body)
        self.assertEqual((first.status_code,second.status_code),(201,200))
        self.assertEqual(first.data['correction'],second.data['correction'])
        self.assertEqual(self.correction(data={**body,'amount':21000}).status_code,409)
        self.assertEqual(self.correction().status_code,409)
        self.assertEqual(MonthlyCharge.objects.count(),2)

    def test_only_active_superadmin_and_strict_amount_reason_inputs(self):
        for actor in (self.guardian,self.teacher,self.other):
            self.assertEqual(self.correction(person=actor).status_code,403)
        path=f'/api/cobros/monthly/{self.charge_id}/corregir/'
        self.assertEqual(APIClient().post(path,self.correction_body(),format='json',secure=True).status_code,401)
        for changes in ({'actor_id':self.root.pk},{'student_id':self.student.pk},{'amount':True},
                        {'amount':20.5},{'amount':-1},{'amount':30000},{'reason':' '},{'reason':'x'*301}):
            self.assertEqual(self.correction(data=self.correction_body(**changes)).status_code,400)
        self.assertEqual(self.correction(data=self.correction_body(expected_amount=29999)).status_code,409)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_confirmed_flow_and_transfer_cannot_be_corrected(self):
        self.create(); self.gateway.status=2; self.verify()
        self.assertEqual(self.correction().status_code,409)
        extra=self.extra()
        self.legacy_transfer(kind='extraordinary',charge_id=extra.pk)
        self.assertEqual(self.correction(kind='extraordinary',identifier=extra.pk).status_code,409)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_pending_unknown_review_and_excess_block_without_provider_http(self):
        self.create(); order=FlowOrder.objects.get()
        for state in ('creating','unknown','pending','review','paid','excess'):
            FlowOrder.objects.filter(pk=order.pk).update(state=state)
            self.assertEqual(self.correction().status_code,409)
        self.assertFalse(self.gateway.queries); self.assertFalse(ChargeCancellation.objects.exists())

    def test_terminal_order_must_be_freshly_verified(self):
        self.closed_order(); before=len(self.gateway.queries)
        self.assertEqual(self.correction().status_code,201)
        self.assertEqual(len(self.gateway.queries),before+1)

    def test_unavailable_or_changed_provider_state_never_replaces_original(self):
        self.closed_order(); self.gateway.status_error=FlowError('connection_unconfirmed')
        self.assertEqual(self.correction().status_code,409)
        self.assertEqual(MonthlyCharge.objects.count(),1)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_audit_failure_rolls_back_cancellation_and_new_charge(self):
        with patch('club.charge_corrections.MonthlyChargeEvent.objects.create',side_effect=RuntimeError('synthetic')):
            with self.assertRaises(RuntimeError):
                correct_charge(self.root,'monthly',self.charge_id,self.correction_body())
        self.assertEqual(MonthlyCharge.objects.count(),1)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_monthly_zero_is_nonpayable_and_extraordinary_zero_requires_cancellation(self):
        result=self.correction(data=self.correction_body(amount=0))
        self.assertEqual(result.status_code,201)
        new=result.data['correction']['replacement_id']
        self.assertEqual(self.create(charge_id=new).status_code,409)
        statement=self.client_for(self.guardian).get('/api/mensualidades/',secure=True).data
        corrected=next(row for row in statement['results'] if row['id']==new)
        self.assertEqual(corrected['status_name'],'Sin cobro · corregido')
        extra=self.extra()
        self.assertEqual(self.correction(kind='extraordinary',identifier=extra.pk,data=self.correction_body(amount=0)).status_code,400)

    def test_second_correction_forms_chain_and_keeps_single_root_and_current_debt(self):
        first=self.correction().data['correction']['replacement_id']
        second=self.correction(identifier=first,data=self.correction_body(expected_amount=20000,amount=25000))
        self.assertEqual(second.status_code,201)
        latest=MonthlyCharge.objects.get(pk=second.data['correction']['replacement_id'])
        self.assertEqual(str(latest.correction_root_id),self.charge_id)
        summary=self.client_for(self.guardian).get('/api/mensualidades/',secure=True).data['summary']
        self.assertEqual(summary['payable_amount'],25000)
        self.assertFalse(self.preview().data['can_issue'])

    def test_old_pending_or_excess_payment_blocks_collection_on_replacement(self):
        old=self.closed_order(); new_id=self.correction().data['correction']['replacement_id']
        self.gateway.status=2; self.assertEqual(self.verify(old).data['order']['state'],'excess')
        self.assertEqual(self.create(charge_id=new_id).status_code,409)
        self.assertEqual(self.transfer(charge_id=new_id,data=self.data(amount=20000)).status_code,410)
        self.assertEqual(self.correction(identifier=new_id,data=self.correction_body(expected_amount=20000,amount=21000)).status_code,409)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_reused_request_from_another_issued_charge_is_rejected_without_cancellation(self):
        original=MonthlyCharge.objects.get(pk=self.charge_id)
        self.assertEqual(self.correction(data=self.correction_body(request_id=str(original.request_id))).status_code,409)
        self.assertFalse(ChargeCancellation.objects.exists())

    def test_root_uniqueness_and_one_successor_enforced_by_database(self):
        new_id=self.correction().data['correction']['replacement_id']
        original=MonthlyCharge.objects.get(pk=self.charge_id)
        root_copy=copy(original); root_copy.pk=uuid4(); root_copy.request_id=uuid4()
        with self.assertRaises(IntegrityError), transaction.atomic(): root_copy.save(force_insert=True)
        child_copy=copy(MonthlyCharge.objects.get(pk=new_id)); child_copy.pk=uuid4(); child_copy.request_id=uuid4()
        with self.assertRaises(IntegrityError), transaction.atomic(): child_copy.save(force_insert=True)

    def test_future_due_date_is_not_shortened(self):
        due=timezone.localdate(timezone=club_timezone())+timedelta(days=30)
        MonthlyCharge.objects.filter(pk=self.charge_id).update(due_date=due)
        result=self.correction()
        self.assertEqual(result.data['correction']['due_date'],due.isoformat())

    def test_live_correction_keeps_production_scope_and_cannot_fall_back_to_sandbox(self):
        from .flow_environment import checkout_policy
        extra=self.extra(amount=351)
        with override_settings(FLOW_PRODUCTION_CHARGE_ID=str(extra.pk),FLOW_PRODUCTION_CHARGE_IDS=''):
            result=self.correction(kind='extraordinary',identifier=extra.pk,
                data=self.correction_body(expected_amount=351,amount=352))
            self.assertEqual(result.status_code,201)
            new=ExtraordinaryCharge.objects.get(pk=result.data['correction']['replacement_id'])
            policy=checkout_policy('extraordinary',new.pk,new.amount,correction_root_id=new.correction_root_id)
            self.assertEqual(policy['flow_environment'],'production')
            self.assertFalse(policy['flow_creation_enabled'])


class ChargeCorrectionConcurrencyTests(CorrectionFixtures, TransactionTestCase):
    def setUp(self): self.prepare_payments()
    def race(self, first, second):
        barrier=Barrier(2)
        def execute(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action().status_code
            finally: close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            left=pool.submit(execute,first); right=pool.submit(execute,second)
            return left.result(timeout=30),right.result(timeout=30)

    def test_two_corrections_cannot_both_create_successors(self):
        self.assertEqual(sorted(self.race(self.correction,self.correction)),[201,409])
        self.assertEqual((MonthlyCharge.objects.count(),ChargeCancellation.objects.count()),(2,1))

    def test_payment_creation_and_correction_cannot_both_succeed(self):
        self.assertEqual(sorted(self.race(self.correction,self.create)),[201,409])
        self.assertFalse(ChargeCancellation.objects.exists() and FlowOrder.objects.exists())

    def test_same_request_concurrently_reuses_one_replacement(self):
        data=self.correction_body()
        self.assertEqual(sorted(self.race(lambda:self.correction(data=data),lambda:self.correction(data=data))),[200,201])
        self.assertEqual((MonthlyCharge.objects.count(),ChargeCancellation.objects.count()),(2,1))

    def test_provider_verification_runs_outside_financial_transaction(self):
        self.closed_order(); original=self.gateway.payment_status
        def response(*args,**kwargs):
            self.assertFalse(connection.in_atomic_block)
            return original(*args,**kwargs)
        with patch.object(self.gateway,'payment_status',side_effect=response):
            self.assertEqual(self.correction().status_code,201)
