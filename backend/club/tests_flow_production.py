"""All provider calls are mocked. These tests never create or pay real Flow orders."""
import json
from datetime import date
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from config.time_display import club_timezone
from .flow_client import FlowError, FlowProductionClient, FlowSandboxClient
from .flow_environment import checkout_policy, creation_environment
from .flow_payments import order_data
from .models import ExtraordinaryCharge, FlowOrder, PaymentCredit
from .payment_history import payment_rows, payment_data
from .tests_flow_connection import CONFIG, FakeOpener
from .tests_flow_payments import PaymentFixtures, Gateway

LIVE = dict(FLOW_PRODUCTION_API_KEY='live-api-key-synthetic-012345',
            FLOW_PRODUCTION_SECRET_KEY='live-secret-synthetic-012345',
            FLOW_PRODUCTION_ENABLED=True, FLOW_PRODUCTION_DEMO_AMOUNT='351',
            FLOW_PRODUCTION_MERCHANT_NAME='Comercio sintético autorizado')


class LiveGateway(Gateway):
    api_key = LIVE['FLOW_PRODUCTION_API_KEY']

    def create_payment(self, *args):
        result = super().create_payment(*args)
        result['checkout_url'] = result['checkout_url'].replace('sandbox.flow.cl', 'www.flow.cl')
        return result


@override_settings(**{**CONFIG, **LIVE, 'FLOW_ENABLED':True})
class ProductionTransportTests(SimpleTestCase):
    def transport(self, opener):
        return FlowProductionClient(api_key=LIVE['FLOW_PRODUCTION_API_KEY'],
            secret_key=LIVE['FLOW_PRODUCTION_SECRET_KEY'],environment='production',opener=opener)

    def test_real_transport_uses_only_official_host_and_card_method(self):
        opener=FakeOpener(json.dumps({'flowOrder':1,'token':'synthetic_token_012345','url':'https://www.flow.cl/app/web/pay.php'}).encode())
        result=self.transport(opener).create_payment(str(uuid4()),351,'payer@example.org','https://club-ayuwn.onrender.com/confirm/','https://club-ayuwn.onrender.com/return/')
        request=opener.requests[0][0]
        self.assertEqual(urlsplit(request.full_url).netloc,'www.flow.cl')
        self.assertEqual(parse_qs(request.data.decode())['paymentMethod'],['1'])
        self.assertEqual(parse_qs(request.data.decode())['amount'],['351'])
        self.assertTrue(result['checkout_url'].startswith('https://www.flow.cl/'))

    def test_live_transport_rejects_sandbox_or_foreign_checkout(self):
        for host in ('sandbox.flow.cl','www.flow.cl.attacker.invalid','flow.cl'):
            opener=FakeOpener(json.dumps({'flowOrder':1,'token':'synthetic_token_012345','url':f'https://{host}/app/web/pay.php'}).encode())
            with self.assertRaises(FlowError):
                self.transport(opener).create_payment(str(uuid4()),351,'payer@example.org','https://example.org/confirm/','https://example.org/return/')

    def test_live_disabled_and_amount_outside_cap_never_contact_provider(self):
        opener=FakeOpener()
        for amount in (350,1001):
            with self.assertRaises(FlowError):
                self.transport(opener).create_payment(str(uuid4()),amount,'payer@example.org','https://example.org/confirm/','https://example.org/return/')
        with override_settings(FLOW_PRODUCTION_ENABLED=False), self.assertRaises(FlowError):
            self.transport(opener).create_payment(str(uuid4()),351,'payer@example.org','https://example.org/confirm/','https://example.org/return/')
        self.assertEqual(opener.requests,[])

    def test_production_keys_cannot_reuse_sandbox_credentials(self):
        with override_settings(FLOW_PRODUCTION_API_KEY=CONFIG['FLOW_API_KEY']), self.assertRaises(FlowError):
            FlowProductionClient.from_settings()
        with self.assertRaises(FlowError):
            FlowSandboxClient(api_key=LIVE['FLOW_PRODUCTION_API_KEY'],secret_key=LIVE['FLOW_PRODUCTION_SECRET_KEY'],environment='production')

    def test_production_connection_probe_is_read_only_even_when_creation_paused(self):
        opener=FakeOpener()
        with override_settings(FLOW_PRODUCTION_ENABLED=False):
            result=self.transport(opener).check_connection(date(2026,11,25))
        request=opener.requests[0][0]
        self.assertEqual(request.method,'GET')
        self.assertEqual(urlsplit(request.full_url).path,'/api/payment/getTransactions')
        self.assertEqual((result['environment'],result['payment_creation_available']),('production',False))


@override_settings(FLOW_PRODUCTION_CHARGE_ID='', FLOW_PRODUCTION_CHARGE_IDS='')
class ProductionSelectionTests(SimpleTestCase):
    def test_csv_and_legacy_id_select_only_named_extraordinary_charges(self):
        first, second, other = uuid4(), uuid4(), uuid4()
        with override_settings(FLOW_PRODUCTION_CHARGE_ID=str(first),
                               FLOW_PRODUCTION_CHARGE_IDS=f' {second}, {second} '):
            for charge in (first, second):
                self.assertEqual(creation_environment('extraordinary', charge), 'production')
                self.assertEqual(creation_environment('monthly', charge), 'sandbox')
            self.assertEqual(creation_environment('extraordinary', other), 'sandbox')

    def test_empty_selection_keeps_sandbox(self):
        self.assertEqual(creation_environment('extraordinary', uuid4()), 'sandbox')

    def test_malformed_selection_fails_closed(self):
        for value in ('not-a-uuid', str(uuid4()) + ',', ['invalid']):
            with override_settings(FLOW_PRODUCTION_CHARGE_IDS=value):
                with self.assertRaises(FlowError):
                    creation_environment('extraordinary', uuid4())
                self.assertFalse(checkout_policy('extraordinary', uuid4(), 351)['flow_creation_enabled'])

    def test_ten_distinct_ids_allowed_and_eleventh_rejected(self):
        ids = [str(uuid4()) for _ in range(11)]
        with override_settings(FLOW_PRODUCTION_CHARGE_IDS=','.join(ids[:10])):
            self.assertEqual(creation_environment('extraordinary', ids[9]), 'production')
        with override_settings(FLOW_PRODUCTION_CHARGE_IDS=','.join(ids)):
            with self.assertRaises(FlowError):
                creation_environment('extraordinary', ids[0])


class ProductionPaymentTests(PaymentFixtures,TestCase):
    def setUp(self):
        self.prepare_payments()
        today=timezone.localdate(timezone=club_timezone())
        self.extra=ExtraordinaryCharge.objects.create(student=self.student,concept='Demostración real autorizada',
            concept_key='demostracion real autorizada',purpose='other',period=today.replace(day=1),amount=351,
            reason='Prueba sintética sin dinero real',timing='immediate',collection_month=today.replace(day=1),
            due_date=today,issued_by=self.root,request_id=uuid4(),payload_digest='f'*64)
        config=override_settings(**LIVE,FLOW_PRODUCTION_CHARGE_ID=str(self.extra.pk),FLOW_PRODUCTION_CHARGE_IDS='')
        config.enable();self.addCleanup(config.disable)
        self.live=LiveGateway()
        transport=patch('club.flow_payments.client_for_environment',side_effect=lambda env:self.live if env=='production' else self.gateway)
        transport.start();self.addCleanup(transport.stop)
        policy=patch('club.flow_client.FlowProductionClient.from_settings',return_value=self.live)
        policy.start();self.addCleanup(policy.stop)

    def real_create(self, **extra):
        return self.create(kind='extraordinary',charge_id=self.extra.pk,confirm_real_payment=True,**extra)

    def test_only_allowlisted_charge_is_live_and_other_charges_stay_sandbox(self):
        policy=checkout_policy('extraordinary',self.extra.pk,351)
        self.assertEqual(policy['flow_environment'],'production')
        self.assertTrue(policy['flow_creation_enabled'])
        self.assertEqual(checkout_policy('monthly',self.charge_id,30000)['flow_environment'],'sandbox')
        created=self.real_create()
        self.assertEqual(created.status_code,201)
        self.assertEqual((created.data['order']['environment'],created.data['order']['is_test']),('production',False))
        self.assertEqual(len(self.gateway.calls),0)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_retries_reuse_live_order_without_second_provider_call(self):
        receipt=str(uuid4())
        first=self.real_create(request_id=receipt)
        for receipt in (receipt,str(uuid4())):
            again=self.real_create(request_id=receipt)
            self.assertEqual(again.data['order']['id'],first.data['order']['id'])
        self.assertEqual(len(self.live.calls),1)

    def test_live_checkout_uses_live_key_and_is_visible_only_to_requesting_guardian(self):
        response = self.real_create()
        self.assertEqual(response.status_code, 201)
        checkout = response.data['order']['checkout_url']
        self.assertIsNotNone(checkout)
        self.assertEqual(urlsplit(checkout).netloc, 'www.flow.cl')
        order = FlowOrder.objects.get()
        self.assertEqual(order_data(order, self.guardian)['checkout_url'], checkout)
        self.assertIsNone(order_data(order, self.root)['checkout_url'])
        from .models import Guardianship
        Guardianship.objects.create(student=self.student, guardian=self.other, kind='secondary', can_pay=True)
        self.assertIsNone(order_data(order, self.other)['checkout_url'])
        with override_settings(FLOW_API_KEY='changed-sandbox-key'):
            self.assertEqual(order_data(order, self.guardian)['checkout_url'], checkout)
        with override_settings(FLOW_PRODUCTION_API_KEY='different-live-merchant'):
            self.assertIsNone(order_data(order, self.guardian)['checkout_url'])

    def test_live_checkout_hidden_when_paid_expired_or_paused(self):
        from datetime import timedelta
        self.real_create(); order = FlowOrder.objects.get()
        with override_settings(FLOW_PRODUCTION_ENABLED=False):
            self.assertIsNone(order_data(order, self.guardian)['checkout_url'])
        order.expires_at = timezone.now()-timedelta(seconds=1)
        self.assertIsNone(order_data(order, self.guardian)['checkout_url'])
        order.refresh_from_db()
        self.live.status = 2
        self.verify(order); order.refresh_from_db()
        self.assertIsNone(order_data(order, self.guardian)['checkout_url'])

    def test_verified_live_payment_updates_statement_and_history_without_test_label(self):
        self.real_create();order=FlowOrder.objects.get()
        self.live.status=2
        result=self.verify(order)
        self.assertTrue(result.data['verification_confirmed'])
        self.assertEqual(PaymentCredit.objects.count(),1)
        row=payment_rows(self.root).get()
        data=payment_data(row,self.root)
        self.assertEqual((data['is_test'],data['environment'],data['method_name']),(False,'production','Flow real'))
        statement=self.client_for(self.guardian).get('/api/mensualidades/')
        # Use the consolidated endpoint used by the app, without exposing order tokens.
        self.assertEqual(statement.status_code,200)
        charge=next(row for row in statement.data['results'] if row['id']==str(self.extra.pk))
        self.assertEqual((charge['status'],charge['payment_is_test'],charge['payment_method']),('paid',False,'flow_production'))
        self.assertNotIn('token',data)
        self.verify(order)
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_pausing_live_hides_checkout_but_keeps_status_verification_working(self):
        self.real_create();order=FlowOrder.objects.get()
        self.live.status=2
        with override_settings(FLOW_PRODUCTION_ENABLED=False):
            self.assertIsNone(order_data(order,self.guardian)['checkout_url'])
            self.assertFalse(checkout_policy('extraordinary',self.extra.pk,351)['flow_creation_enabled'])
            self.assertEqual(self.real_create().status_code,503)
            self.assertTrue(self.verify(order).data['verification_confirmed'])
        self.assertEqual(len(self.live.calls),1)

    def test_sandbox_and_production_provider_ids_do_not_collide(self):
        sandbox=self.create();real=self.real_create()
        self.assertEqual((sandbox.status_code,real.status_code),(201,201))
        self.assertEqual(FlowOrder.objects.values_list('flow_id',flat=True).distinct().count(),1)
        self.gateway.status=2
        sandbox_order=FlowOrder.objects.get(environment='sandbox')
        self.verify(sandbox_order)
        self.assertEqual(len(self.gateway.queries),1)
        self.assertEqual(len(self.live.queries),0)
        self.assertEqual(PaymentCredit.objects.get().order.environment,'sandbox')

    def test_amount_change_or_missing_merchant_fails_before_provider(self):
        for changes in ({'FLOW_PRODUCTION_DEMO_AMOUNT':'500'},{'FLOW_PRODUCTION_MERCHANT_NAME':''}):
            with override_settings(**changes):
                self.assertEqual(self.real_create().status_code,503)
        self.assertEqual(self.live.calls,[])
        self.assertFalse(FlowOrder.objects.exists())

    def test_client_cannot_choose_live_environment_or_amount(self):
        for changes in ({'environment':'production'},{'amount':1}):
            self.assertEqual(self.real_create(**changes).status_code,400)
        self.assertEqual(self.live.calls,[])

    def test_older_client_without_real_money_ack_cannot_create_order(self):
        response=self.create(kind='extraordinary',charge_id=self.extra.pk)
        self.assertEqual(response.status_code,400)
        self.assertEqual(self.live.calls,[])
        self.assertFalse(FlowOrder.objects.exists())

    def test_unauthorized_roles_and_revoked_payment_faculty_cannot_create_live(self):
        self.assertEqual(self.real_create(person=self.root).status_code,403)
        self.link.can_pay=False;self.link.save(update_fields=['can_pay'])
        self.assertEqual(self.real_create().status_code,404)
        self.assertEqual(self.live.calls,[])

    def test_mismatched_amount_remains_review_without_credit(self):
        self.real_create();self.live.status=2;self.live.overrides={'amount':352}
        result=self.verify(FlowOrder.objects.get())
        self.assertFalse(result.data['verification_confirmed'])
        self.assertEqual(result.data['order']['state'],'review')
        self.assertFalse(PaymentCredit.objects.exists())

    def test_separate_allowlisted_demos_each_have_one_payment_and_receipt(self):
        other = ExtraordinaryCharge.objects.get(pk=self.extra.pk)
        other.pk = uuid4(); other.request_id = uuid4()
        other.concept = 'Segunda demostración'; other.concept_key = 'segunda demostracion'
        other.save(force_insert=True)
        with override_settings(FLOW_PRODUCTION_CHARGE_IDS=str(other.pk)):
            first = self.real_create()
            second = self.create(kind='extraordinary', charge_id=other.pk, confirm_real_payment=True)
            self.assertEqual((first.status_code, second.status_code), (201, 201))
            self.assertNotEqual(first.data['order']['id'], second.data['order']['id'])
            self.live.status = 2
            for order in FlowOrder.objects.order_by('id'):
                self.assertTrue(self.verify(order).data['verification_confirmed'])
                self.assertTrue(self.verify(order).data['verification_confirmed'])
            self.assertEqual(PaymentCredit.objects.count(), 2)
            self.assertEqual(PaymentCredit.objects.values('extraordinary_charge_id').distinct().count(), 2)
            self.assertEqual(self.real_create().status_code, 409)
            self.assertEqual(self.create(kind='extraordinary', charge_id=other.pk, confirm_real_payment=True).status_code, 409)
        self.assertEqual(len(self.live.calls), 2)

    def test_matching_amount_alone_does_not_authorize_a_new_demo(self):
        with override_settings(FLOW_PRODUCTION_CHARGE_ID=''):
            policy = checkout_policy('extraordinary', self.extra.pk, 351)
            self.assertEqual(policy['flow_environment'], 'sandbox')
            self.assertEqual(self.real_create().status_code, 400)
        self.assertEqual(self.live.calls, [])

    def test_invalid_multi_selection_prevents_provider_contact(self):
        with override_settings(FLOW_PRODUCTION_CHARGE_IDS='invalid'):
            self.assertEqual(self.real_create().status_code, 503)
        self.assertEqual(self.live.calls, [])
        self.assertFalse(FlowOrder.objects.exists())

    def test_callback_confirms_after_logout_or_expiry_without_relying_on_selection(self):
        from accounts.models import AuthSession
        from datetime import timedelta
        self.real_create(); order = FlowOrder.objects.get()
        AuthSession.objects.create(user=self.guardian, expires_at=timezone.now()-timedelta(minutes=1),
                                   revoked_at=timezone.now())
        self.live.status = 2
        nonce = parse_qs(urlsplit(self.live.calls[0][3]).query)['nonce'][0]
        with override_settings(FLOW_PRODUCTION_ENABLED=False, FLOW_PRODUCTION_CHARGE_ID='',
                               FLOW_PRODUCTION_CHARGE_IDS=''):
            for _ in range(2):
                self.assertEqual(self.callback(order, nonce=nonce).status_code, 200)
        self.assertEqual(PaymentCredit.objects.count(), 1)
        self.assertEqual(PaymentCredit.objects.get().order.environment, 'production')
