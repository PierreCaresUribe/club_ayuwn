from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from config.time_display import club_timezone
from .models import BankTransfer, BankTransferEvent, PaymentCredit, FlowOrder, ExtraordinaryCharge, Guardianship
from .tests_flow_payments import PaymentFixtures


class TransferFixtures(PaymentFixtures):
    def data(self, **changes):
        return {'request_id':str(uuid4()), 'amount':30000, 'reference':'DEMO-BANCO-12345',
            'received_on':timezone.localdate(timezone=club_timezone()).isoformat(),
            'verified_received':True, **changes}

    def transfer(self, person=None, kind='monthly', charge_id=None, data=None):
        return self.client_for(person or self.root).post(
            f'/api/cobros/{kind}/{charge_id or self.charge_id}/transferencia/',
            self.data() if data is None else data, format='json', secure=True)

    def extra(self, amount=30000, future=False):
        today=timezone.localdate(timezone=club_timezone())
        month=(today.replace(day=1)+timedelta(days=32)).replace(day=1) if future else today.replace(day=1)
        return ExtraordinaryCharge.objects.create(student=self.student,concept='Concepto de prueba',
            concept_key='concepto de prueba futuro' if future else 'concepto de prueba',purpose='other',period=today.replace(day=1),
            amount=amount,reason='Prueba',timing='next_month' if future else 'immediate',
            collection_month=month,due_date=month,issued_by=self.root,request_id=uuid4(),payload_digest='c'*64)


class BankTransferTests(TransferFixtures, TestCase):
    def setUp(self):self.prepare_payments()

    def test_full_transfer_creates_one_independent_credit_and_server_audit(self):
        response=self.transfer()
        self.assertEqual(response.status_code,201)
        row=BankTransfer.objects.get();credit=PaymentCredit.objects.get();event=BankTransferEvent.objects.get()
        self.assertEqual((row.amount,row.verified_by,row.is_test),(30000,self.root,True))
        self.assertEqual((credit.transfer,credit.order_id,credit.amount),(row,None,30000))
        self.assertEqual((event.actor,event.transfer,event.action),(self.root,row,'confirmed'))
        self.assertLess(abs((timezone.now()-row.verified_at).total_seconds()),10)
        self.assertFalse(FlowOrder.objects.exists());self.assertFalse(self.gateway.calls)
        detail=self.client_for(self.root).get(f'/api/pagos/transferencias/{row.pk}/',secure=True)
        self.assertEqual(detail.data['transfer']['reference'],'DEMO-BANCO-12345')
        self.assertEqual(detail.data['transfer']['verified_by_name'],'Administración')

    def test_guardian_and_admin_see_paid_and_guardian_totals_exclude_transfer_without_bank_reference(self):
        row=self.transfer().data['transfer']
        guardian=self.client_for(self.guardian).get('/api/mensualidades/',secure=True)
        self.assertEqual(guardian.data['summary']['payable_amount'],0)
        item=guardian.data['results'][0]
        self.assertEqual((item['status'],item['payment_method'],item['can_pay_online']),('paid','bank_transfer',False))
        self.assertIn('transferencia',item['status_name'])
        self.assertNotIn(row['reference'],str(guardian.data))
        self.assertNotIn('verified_by_id',str(guardian.data))
        admin=self.client_for(self.root).get('/api/mensualidades/',secure=True)
        self.assertEqual(admin.data['results'][0]['transfer_id'],row['id'])

    def test_guardian_teacher_anonymous_cannot_register_preview_or_read_private_transfer(self):
        row=self.transfer().data['transfer']
        path=f'/api/cobros/monthly/{self.charge_id}/transferencia/'
        for person in (self.guardian,self.teacher,self.other):
            self.assertEqual(self.transfer(person=person).status_code,403)
            self.assertEqual(self.client_for(person).get(path,secure=True).status_code,403)
            self.assertEqual(self.client_for(person).get(f"/api/pagos/transferencias/{row['id']}/",secure=True).status_code,403)
        self.assertEqual(APIClient().post(path,self.data(),format='json',secure=True).status_code,401)
        self.assertEqual(BankTransfer.objects.count(),1)

    def test_idempotent_receipt_replays_but_changed_payload_conflicts(self):
        data=self.data();first=self.transfer(data=data)
        second=self.transfer(data=data)
        self.assertEqual((first.status_code,second.status_code),(201,200))
        self.assertEqual(first.data['transfer']['id'],second.data['transfer']['id'])
        self.assertEqual(self.transfer(data={**data,'reference':'OTRA'}).status_code,409)
        self.assertEqual(BankTransfer.objects.count(),1);self.assertEqual(BankTransferEvent.objects.count(),1)

    def test_duplicate_operation_for_another_concept_is_rejected_after_reference_normalization(self):
        self.transfer(data=self.data(reference='demo  banco-123'))
        extra=self.extra()
        self.assertEqual(self.transfer(kind='extraordinary',charge_id=extra.pk,
            data=self.data(reference='DEMO BANCO-123')).status_code,409)
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_partial_zero_negative_overpayment_and_unverified_or_future_receipt_are_rejected(self):
        future=(timezone.localdate(timezone=club_timezone())+timedelta(days=1)).isoformat()
        for values in ({'amount':0},{'amount':-1},{'amount':1},{'amount':30001},
                       {'verified_received':False},{'received_on':future},{'reference':'<script>'},
                       {'reference':'x\ny'},{'reference':' '}):
            self.assertEqual(self.transfer(data=self.data(**values)).status_code,400)
        self.assertFalse(BankTransfer.objects.exists());self.assertFalse(PaymentCredit.objects.exists())

    def test_cash_actor_timestamp_and_other_unknown_input_are_rejected(self):
        for extra in ({'method':'cash'},{'verified_by_id':self.root.pk},{'verified_at':'2020-01-01'},
                      {'bank_statement_file':'picture.png'},{'is_test':False}):
            self.assertEqual(self.transfer(data=self.data(**extra)).status_code,400)
        self.assertEqual(self.transfer(kind='cash').status_code,400)
        self.assertFalse(BankTransfer.objects.exists())

    def test_flow_open_states_and_expired_unknown_orders_block_transfer(self):
        self.create();order=FlowOrder.objects.get()
        for state in ('creating','unknown','pending','review'):
            FlowOrder.objects.filter(pk=order.pk).update(state=state,expires_at=timezone.now()-timedelta(days=1))
            self.assertEqual(self.transfer().status_code,409)
        self.assertFalse(BankTransfer.objects.exists())

    def test_flow_paid_or_already_transferred_concept_cannot_be_paid_again(self):
        self.create();self.gateway.status=2;self.verify()
        self.assertEqual(self.transfer().status_code,409)
        self.assertFalse(BankTransfer.objects.exists())
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_failed_flow_creation_can_be_followed_by_transfer_and_late_flow_payment_is_excess(self):
        self.create();order=FlowOrder.objects.get()
        self.gateway.status=3;self.verify(order)
        self.assertEqual(self.transfer().status_code,201)
        self.assertEqual(self.transfer(data=self.data(reference='OTRO-REF')).status_code,409)
        self.gateway.status=2
        self.assertEqual(self.verify(order).data['order']['state'],'excess')
        credit=PaymentCredit.objects.get()
        self.assertIsNotNone(credit.transfer_id);self.assertIsNone(credit.order_id)
        self.assertEqual(FlowOrder.objects.count(),1)

    def test_audit_failure_rolls_back_transfer_and_credit(self):
        with patch('club.bank_transfers.BankTransferEvent.objects.create',side_effect=RuntimeError('audit failed')):
            with self.assertRaises(RuntimeError):self.transfer()
        self.assertFalse(BankTransfer.objects.exists());self.assertFalse(PaymentCredit.objects.exists())

    def test_extraordinary_payment_is_shown_as_transfer_and_future_concept_is_blocked(self):
        row=self.extra()
        self.assertEqual(self.transfer(kind='extraordinary',charge_id=row.pk).status_code,201)
        response=self.client_for(self.root).get('/api/cobros-extraordinarios/',secure=True)
        self.assertEqual(response.data['results'][0]['payment_method'],'bank_transfer')
        future=self.extra(future=True)
        self.assertEqual(self.transfer(kind='extraordinary',charge_id=future.pk).status_code,409)

    def test_preview_uses_server_day_and_no_write_and_rechecks_post(self):
        path=f'/api/cobros/monthly/{self.charge_id}/transferencia/'
        preview=self.client_for(self.root).get(path,secure=True)
        self.assertEqual(preview.data['server_date'],timezone.localdate(timezone=club_timezone()).isoformat())
        self.assertTrue(preview.data['can_register']);self.assertFalse(BankTransfer.objects.exists())
        self.create()
        self.assertEqual(self.transfer().status_code,409)
        self.assertFalse(self.client_for(self.root).get(path,secure=True).data['can_register'])

    def test_database_credit_requires_exactly_one_source_and_blocks_duplicate_bank_operation(self):
        row=self.transfer().data['transfer'];credit=PaymentCredit.objects.get()
        for values in ({'order':None,'transfer':None},):
            with self.assertRaises(IntegrityError),transaction.atomic():
                PaymentCredit.objects.filter(pk=credit.pk).update(**values)
        transfer=BankTransfer.objects.get()
        with self.assertRaises(IntegrityError),transaction.atomic():
            BankTransfer.objects.create(amount=transfer.amount,reference=transfer.reference,
                reference_key=transfer.reference_key,received_on=transfer.received_on,
                verified_by=self.root,request_id=uuid4(),payload_digest='x'*64)
        with self.assertRaises(IntegrityError),transaction.atomic():
            BankTransfer.objects.filter(pk=transfer.pk).update(is_test=False)

    def test_revoked_faculty_hides_paid_concept_and_deactivated_admin_cannot_register(self):
        self.transfer()
        Guardianship.objects.filter(pk=self.link.pk).update(can_pay=False)
        self.assertEqual(self.client_for(self.guardian).get('/api/mensualidades/',secure=True).data['results'],[])
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(self.transfer().status_code,401)


class BankTransferConcurrencyTests(TransferFixtures, TransactionTestCase):
    def setUp(self):self.prepare_payments()

    def race(self, actions):
        barrier=Barrier(2)
        def run(action):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                return action().status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run,actions))

    def test_two_admin_requests_create_one_credit(self):
        results=self.race([lambda:self.transfer(data=self.data(reference='DEMO-A')),
                           lambda:self.transfer(data=self.data(reference='DEMO-B'))])
        self.assertEqual(sorted(results),[201,409])
        self.assertEqual(BankTransfer.objects.count(),1);self.assertEqual(PaymentCredit.objects.count(),1)

    def test_transfer_racing_flow_reservation_never_creates_two_payable_sources(self):
        results=self.race([lambda:self.transfer(),lambda:self.create()])
        self.assertEqual(sorted(results),[201,409])
        self.assertEqual(BankTransfer.objects.count()+FlowOrder.objects.count(),1)
        self.assertLessEqual(PaymentCredit.objects.count(),1)
