from datetime import date, timedelta
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from config.time_display import club_timezone
from .bank_transfers import transfer_data
from .flow_payments import source_model
from .models import BankTransfer, BankTransferEvent, PaymentCredit, FlowOrder, ExtraordinaryCharge, Guardianship
from .tests_flow_payments import PaymentFixtures


class TransferFixtures(PaymentFixtures):
    def data(self, **changes):
        return {'request_id': str(uuid4()), 'amount': 30000, 'reference': 'DEMO-BANCO-12345',
                'received_on': timezone.localdate(timezone=club_timezone()).isoformat(),
                'verified_received': True, **changes}

    def transfer(self, person=None, kind='monthly', charge_id=None, data=None):
        return self.client_for(person or self.root).post(
            f'/api/cobros/{kind}/{charge_id or self.charge_id}/transferencia/',
            self.data() if data is None else data, format='json', secure=True)

    def legacy_transfer(self, kind='monthly', charge_id=None, data=None):
        """Seed a pre-policy receipt in an isolated test DB; never call the API."""
        data = self.data() if data is None else data
        charge = source_model(kind).objects.get(pk=charge_id or self.charge_id)
        with transaction.atomic():
            row = BankTransfer.objects.create(amount=data['amount'], reference=data['reference'],
                reference_key=' '.join(data['reference'].upper().split()),
                received_on=date.fromisoformat(data['received_on']), verified_by=self.root,
                request_id=data['request_id'], payload_digest='a'*64)
            PaymentCredit.objects.create(transfer=row, amount=row.amount, **{kind+'_charge':charge})
            BankTransferEvent.objects.create(transfer=row, actor=self.root)
        return Response({'transfer':transfer_data(row), 'replayed':False}, status=201)

    def extra(self, amount=30000, future=False):
        today=timezone.localdate(timezone=club_timezone())
        month=(today.replace(day=1)+timedelta(days=32)).replace(day=1) if future else today.replace(day=1)
        return ExtraordinaryCharge.objects.create(student=self.student,concept='Concepto de prueba',
            concept_key='concepto de prueba futuro' if future else 'concepto de prueba',purpose='other',period=today.replace(day=1),
            amount=amount,reason='Prueba',timing='next_month' if future else 'immediate',
            collection_month=month,due_date=month,issued_by=self.root,request_id=uuid4(),payload_digest='c'*64)


class BankTransferTests(TransferFixtures, TestCase):
    def setUp(self): self.prepare_payments()

    def test_retired_preview_and_post_never_create_or_replay_manual_payments(self):
        for kind, charge_id in [('monthly', self.charge_id), ('extraordinary', self.extra().pk)]:
            path = f'/api/cobros/{kind}/{charge_id}/transferencia/'
            client = self.client_for(self.root)
            self.assertEqual(client.get(path, secure=True).status_code, 410)
            for body in (self.data(), {}, self.data(method='cash'), self.data(request_id='invalid')):
                self.assertEqual(client.post(path, body, format='json', secure=True).status_code, 410)
        self.assertFalse(BankTransfer.objects.exists())
        self.assertFalse(PaymentCredit.objects.exists())
        self.assertFalse(BankTransferEvent.objects.exists())
        self.assertFalse(self.gateway.calls)

    def test_retired_endpoint_still_checks_authentication_and_current_role(self):
        path = f'/api/cobros/monthly/{self.charge_id}/transferencia/'
        for person in (self.guardian, self.teacher, self.other):
            self.assertEqual(self.transfer(person=person).status_code, 403)
            self.assertEqual(self.client_for(person).get(path, secure=True).status_code, 403)
        self.assertEqual(APIClient().post(path, self.data(), format='json', secure=True).status_code, 401)
        type(self.root).objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(self.transfer().status_code, 401)

    def test_old_receipt_cannot_be_replayed_modified_or_deleted(self):
        data = self.data(); self.legacy_transfer(data=data)
        before = (list(BankTransfer.objects.values()), list(PaymentCredit.objects.values()), list(BankTransferEvent.objects.values()))
        self.assertEqual(self.transfer(data=data).status_code, 410)
        row = BankTransfer.objects.get()
        for method in ('post', 'patch', 'put', 'delete'):
            response = getattr(self.client_for(self.root), method)(
                f'/api/pagos/transferencias/{row.pk}/', {}, format='json', secure=True)
            self.assertEqual(response.status_code, 405)
        after = (list(BankTransfer.objects.values()), list(PaymentCredit.objects.values()), list(BankTransferEvent.objects.values()))
        self.assertEqual(before, after)

    def test_old_transfer_remains_paid_in_balances_without_exposing_bank_reference(self):
        row = self.legacy_transfer().data['transfer']
        response = self.client_for(self.guardian).get('/api/mensualidades/', secure=True)
        self.assertEqual(response.data['summary']['payable_amount'], 0)
        item = response.data['results'][0]
        self.assertEqual((item['status'], item['payment_method'], item['can_pay_online']), ('paid', 'bank_transfer', False))
        self.assertNotIn(row['reference'], str(response.data))
        self.assertNotIn('verified_by_id', str(response.data))
        root = self.client_for(self.root).get('/api/mensualidades/', secure=True)
        self.assertEqual(root.data['results'][0]['transfer_id'], row['id'])

    def test_only_active_superadmin_can_read_historic_transfer(self):
        row = self.legacy_transfer().data['transfer']
        path = f"/api/pagos/transferencias/{row['id']}/"
        response = self.client_for(self.root).get(path, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['transfer']['reference'], row['reference'])
        for person in (self.guardian, self.teacher, self.other):
            self.assertEqual(self.client_for(person).get(path, secure=True).status_code, 403)
        self.assertEqual(APIClient().get(path, secure=True).status_code, 401)
        self.assertEqual(self.client_for(self.root).get(f'/api/pagos/transferencias/{uuid4()}/', secure=True).status_code, 404)

    def test_historic_credit_still_blocks_new_flow_payment(self):
        self.legacy_transfer()
        self.assertEqual(self.create().status_code, 409)
        self.assertEqual(PaymentCredit.objects.count(), 1)
        self.assertFalse(FlowOrder.objects.exists())
        self.assertFalse(self.gateway.calls)

    def test_retired_manual_route_does_not_change_open_flow_order(self):
        self.create(); before = list(FlowOrder.objects.values())
        self.assertEqual(self.transfer().status_code, 410)
        self.assertEqual(list(FlowOrder.objects.values()), before)
        self.assertFalse(BankTransfer.objects.exists())
        self.assertFalse(PaymentCredit.objects.exists())

    def test_database_still_rejects_credit_without_source_and_duplicate_transfer(self):
        self.legacy_transfer(); credit = PaymentCredit.objects.get(); transfer = BankTransfer.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            PaymentCredit.objects.filter(pk=credit.pk).update(order=None, transfer=None)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BankTransfer.objects.create(amount=transfer.amount, reference=transfer.reference,
                reference_key=transfer.reference_key, received_on=transfer.received_on,
                verified_by=self.root, request_id=uuid4(), payload_digest='x'*64)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BankTransfer.objects.filter(pk=transfer.pk).update(is_test=False)

    def test_revoked_guardian_faculty_still_hides_historic_payment(self):
        self.legacy_transfer()
        Guardianship.objects.filter(pk=self.link.pk).update(can_pay=False)
        response = self.client_for(self.guardian).get('/api/mensualidades/', secure=True)
        self.assertEqual(response.data['results'], [])
