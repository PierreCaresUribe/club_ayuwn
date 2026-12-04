"""Automatic $351 demo flow. All provider calls use an in-memory fake."""
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from config.time_display import club_timezone
from .models import ExtraordinaryCharge, ExtraordinaryChargeEvent, FlowOrder, PaymentCredit, Guardianship
from .tests_flow_payments import PaymentFixtures
from .tests_flow_production import LIVE, LiveGateway


class AutomaticDemoTests(PaymentFixtures, TestCase):
    def setUp(self):
        self.prepare_payments()
        config = override_settings(**LIVE, FLOW_PRODUCTION_CHARGE_ID='', FLOW_PRODUCTION_CHARGE_IDS='')
        config.enable()
        self.addCleanup(config.disable)
        self.live = LiveGateway()
        transport = patch('club.flow_client.FlowProductionClient.from_settings', return_value=self.live)
        transport.start()
        self.addCleanup(transport.stop)

    def register(self, person=None, **changes):
        today = timezone.localdate(timezone=club_timezone())
        body = dict(request_id=str(uuid4()), student_id=self.student.pk,
                    concept='Demostración explícita '+str(uuid4()), purpose='demo',
                    period=today.strftime('%Y-%m'), amount=351, timing='immediate',
                    due_day=5, expected_collection_month=today.strftime('%Y-%m'),
                    reason='Demostración sintética autorizada, sin dinero real.')
        body.update(changes)
        return self.client_for(person or self.root).post('/api/cobros-extraordinarios/', body, format='json')

    def registered(self):
        result = self.register()
        self.assertEqual(result.status_code, 201, result.data)
        return ExtraordinaryCharge.objects.get(pk=result.data['charge']['id'])

    def pay(self, charge, person=None, **extra):
        return self.create(person=person, kind='extraordinary', charge_id=charge.pk,
                           confirm_real_payment=True, **extra)

    def test_creation_is_audited_and_available_without_ids_but_does_not_contact_flow(self):
        self.assertTrue(self.client_for(self.root).get('/api/cobros-extraordinarios/').data['real_demo_available'])
        charge = self.registered()
        self.assertEqual((charge.purpose, charge.amount), ('demo', 351))
        self.assertEqual(ExtraordinaryChargeEvent.objects.get().actor, self.root)
        self.assertFalse(FlowOrder.objects.exists())
        self.assertEqual(self.live.calls, [])
        statement = self.client_for(self.guardian).get('/api/mensualidades/').data['results']
        row = next(row for row in statement if row['id'] == str(charge.pk))
        self.assertEqual(row['flow_environment'], 'production')
        self.assertTrue(row['can_pay_online'])

    def test_repeated_admin_command_creates_only_one_debt_and_audit(self):
        request = str(uuid4())
        first = self.register(request_id=request, concept='Misma demostración')
        second = self.register(request_id=request, concept='Misma demostración')
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.data['charge']['id'], second.data['charge']['id'])
        self.assertEqual((ExtraordinaryCharge.objects.count(), ExtraordinaryChargeEvent.objects.count()), (1, 1))
        self.assertFalse(FlowOrder.objects.exists())

    def test_separate_demos_are_not_subject_to_legacy_ten_id_limit(self):
        ids = [self.registered().pk for _ in range(11)]
        self.assertEqual(len(set(ids)), 11)
        self.assertFalse(FlowOrder.objects.exists())

    def test_unmarked_351_and_ordinary_monthly_charge_remain_sandbox(self):
        self.register(purpose='other')
        rows = self.client_for(self.guardian).get('/api/mensualidades/').data['results']
        self.assertTrue(all(row['flow_environment'] == 'sandbox' for row in rows))

    def test_guardian_teacher_and_unrelated_guardian_cannot_register_demo(self):
        for actor in (self.guardian, self.teacher, self.other):
            self.assertEqual(self.register(person=actor).status_code, 403)
        self.assertFalse(ExtraordinaryCharge.objects.exists())

    def test_invalid_amount_or_future_collection_is_rejected_without_creating_debt(self):
        for amount in (350, 352, 1000):
            self.assertEqual(self.register(amount=amount).status_code, 400)
        self.assertEqual(self.register(timing='next_month').status_code, 400)
        self.assertFalse(ExtraordinaryCharge.objects.exists())
        self.assertEqual(self.live.calls, [])

    def test_pausing_hides_new_demo_and_does_not_reclassify_existing_charge(self):
        charge = self.registered()
        with override_settings(FLOW_PRODUCTION_ENABLED=False):
            self.assertFalse(self.client_for(self.root).get('/api/cobros-extraordinarios/').data['real_demo_available'])
            self.assertEqual(self.register().status_code, 400)
            row = next(row for row in self.client_for(self.guardian).get('/api/mensualidades/').data['results']
                       if row['id'] == str(charge.pk))
            self.assertEqual((row['flow_environment'], row['can_pay_online']), ('production', False))
            self.assertEqual(self.pay(charge).status_code, 503)
        self.assertEqual(self.live.calls, [])

    def test_missing_real_money_confirmation_and_client_overrides_are_rejected(self):
        charge = self.registered()
        self.assertEqual(self.create(kind='extraordinary', charge_id=charge.pk).status_code, 400)
        for extra in ({'amount': 1}, {'environment': 'production'}, {'real_demo': True}):
            self.assertEqual(self.pay(charge, **extra).status_code, 400)
        self.assertFalse(FlowOrder.objects.exists())

    def test_retries_and_second_guardian_never_create_a_second_provider_order(self):
        charge = self.registered()
        first = self.pay(charge)
        again = self.pay(charge)
        self.assertEqual((first.status_code, again.status_code), (201, 200))
        self.assertEqual(first.data['order']['id'], again.data['order']['id'])
        Guardianship.objects.create(student=self.student, guardian=self.other, kind='secondary', can_pay=True)
        self.assertEqual(self.pay(charge, person=self.other).status_code, 409)
        self.assertEqual((FlowOrder.objects.count(), len(self.live.calls)), (1, 1))

    def test_unrelated_and_revoked_guardian_cannot_start_payment(self):
        charge = self.registered()
        self.assertEqual(self.pay(charge, person=self.other).status_code, 404)
        self.link.can_pay = False
        self.link.save(update_fields=['can_pay'])
        self.assertEqual(self.pay(charge).status_code, 404)
        self.assertEqual(self.live.calls, [])

    def test_confirmed_payment_is_applied_once_and_survives_payment_pause(self):
        charge = self.registered()
        self.assertEqual(self.pay(charge).status_code, 201)
        order = FlowOrder.objects.get()
        self.live.status = 2
        with override_settings(FLOW_PRODUCTION_ENABLED=False):
            self.assertTrue(self.verify(order).data['verification_confirmed'])
            self.verify(order)
        self.assertEqual(PaymentCredit.objects.count(), 1)
        self.assertEqual(self.pay(charge).status_code, 409)
        row = next(row for row in self.client_for(self.guardian).get('/api/mensualidades/').data['results']
                   if row['id'] == str(charge.pk))
        self.assertEqual((row['status'], row['payment_method']), ('paid', 'flow_production'))
        self.assertEqual(len(self.live.calls), 1)

    def test_demo_amount_is_enforced_in_database_and_cannot_be_corrected_into_other_amount(self):
        charge = self.registered()
        with self.assertRaises(IntegrityError), transaction.atomic():
            ExtraordinaryCharge.objects.filter(pk=charge.pk).update(amount=352)
        response = self.client_for(self.root).post(f'/api/cobros/extraordinary/{charge.pk}/corregir/',
            dict(request_id=str(uuid4()), expected_amount=351, amount=500, reason='No cambia el alcance'), format='json')
        self.assertEqual(response.status_code, 400)
        charge.refresh_from_db()
        self.assertEqual(charge.amount, 351)

    def test_unpaid_demo_can_be_cancelled_and_then_cannot_be_paid(self):
        charge = self.registered()
        response = self.client_for(self.root).post(f'/api/cobros/extraordinary/{charge.pk}/anular/',
            dict(request_id=str(uuid4()), reason='Demostración cancelada antes de pagar.'), format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.pay(charge).status_code, 409)
        self.assertEqual(self.live.calls, [])
