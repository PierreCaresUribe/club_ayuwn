import json
import io
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Lock
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit, urlencode
from urllib.error import HTTPError
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from .flow_client import FlowError, FlowSandboxClient
from .models import FlowOrder, FlowOrderEvent, PaymentCredit, Guardianship, ExtraordinaryCharge
from .tests_flow_connection import API_KEY, SECRET, CONFIG, FakeOpener
from .tests_monthly_charges import ChargeFixtures
from .flow_payments import review_legacy_email_rejection
from .training_sessions import SessionConflict


class Gateway:
    api_key=API_KEY

    def __init__(self):
        self.calls=[];self.queries=[];self.error=None;self.status_error=None
        self.status=1;self.overrides={};self.lock=Lock()

    def create_payment(self, reference, amount, email, confirmation_url, return_url):
        with self.lock:
            self.calls.append((reference,amount,email,confirmation_url,return_url))
            count=len(self.calls)
        if self.error:
            raise self.error
        token='sandbox_token_'+reference.replace('-','')
        return {'flow_id':1000+count,'token':token,
                'checkout_url':'https://sandbox.flow.cl/app/web/pay.php?token='+token}

    def payment_status(self, reference, *, token=None):
        self.queries.append((reference,token))
        if self.status_error:
            raise self.status_error
        order=FlowOrder.objects.get(pk=reference)
        return {'flow_id':order.flow_id or 1001,'reference':reference,'amount':order.amount,
                'status':self.status,**self.overrides}


class PaymentFixtures(ChargeFixtures):
    def prepare_payments(self):
        self.prepare()
        self.link.can_pay=True;self.link.save(update_fields=['can_pay'])
        self.charge_id=self.issue().data['charge']['id']
        self.gateway=Gateway()
        config=override_settings(**{**CONFIG,'FLOW_ENABLED':True})
        config.enable();self.addCleanup(config.disable)
        transport=patch('club.flow_payments.FlowSandboxClient.from_settings',return_value=self.gateway)
        transport.start();self.addCleanup(transport.stop)

    def create(self, person=None, request_id=None, email='pagadora@example.invalid', kind='monthly', charge_id=None, **extra):
        return self.client_for(person or self.guardian).post(
            f'/api/cobros/{kind}/{charge_id or self.charge_id}/orden-flow/',
            {'request_id':request_id or str(uuid4()),'email':email,**extra},format='json',secure=True)

    def verify(self, order=None, person=None):
        order=order or FlowOrder.objects.first()
        return self.client_for(person or self.guardian).post(
            f'/api/pagos/flow/ordenes/{order.pk}/consultar/',{},format='json',secure=True)

    def callback(self, order=None, token=None, nonce=None):
        order=order or FlowOrder.objects.first()
        nonce=nonce or parse_qs(urlsplit(self.gateway.calls[0][3]).query)['nonce'][0]
        return APIClient().post(f'/api/pagos/flow/confirmacion/{order.pk}/?'+urlencode({'nonce':nonce}),
            urlencode({'token':token or order.token or 'sandbox_early_callback_token'}),
            content_type='application/x-www-form-urlencoded',secure=True)


class FlowPaymentTests(PaymentFixtures,TestCase):
    def setUp(self):self.prepare_payments()

    def test_order_uses_full_issued_amount_and_creates_no_credit(self):
        result=self.create()
        self.assertEqual(result.status_code,201)
        row=FlowOrder.objects.get()
        self.assertEqual((row.amount,row.currency,row.environment,row.state),(30000,'CLP','sandbox','pending'))
        self.assertEqual(self.gateway.calls[0][0],str(row.pk))
        self.assertEqual(self.gateway.calls[0][1],30000)
        self.assertTrue(result.data['order']['checkout_url'].startswith('https://sandbox.flow.cl/'))
        self.assertNotIn('payer_email',result.data['order'])
        self.assertFalse(PaymentCredit.objects.exists())

    def test_receipt_replay_and_new_uuid_reuse_do_not_call_provider_twice(self):
        request=str(uuid4())
        first=self.create(request_id=request)
        self.assertEqual(self.create(request_id=request).status_code,200)
        self.assertEqual(self.create().status_code,200)
        self.assertEqual(len(self.gateway.calls),1)
        self.assertEqual(FlowOrder.objects.count(),1)
        self.assertEqual(self.create(request_id=request,email='otra@example.invalid').status_code,409)
        self.assertEqual(first.data['order']['id'],str(FlowOrder.objects.get().pk))

    def test_creator_cannot_send_amount_reference_host_currency_or_confirmation(self):
        for extra in ({'amount':1},{'currency':'UF'},{'commerceOrder':'my-order'},
                      {'urlConfirmation':'https://evil.invalid'},{'token':'forged'}):
            self.assertEqual(self.create(**extra).status_code,400)
        self.assertEqual(self.create(email='invalid').status_code,400)
        self.assertFalse(self.gateway.calls)

    def test_admin_teacher_anonymous_and_guardian_without_faculty_cannot_create(self):
        for person in (self.root,self.teacher,self.other):
            self.assertIn(self.create(person=person).status_code,(403,404))
        self.link.can_pay=False;self.link.save(update_fields=['can_pay'])
        self.assertEqual(self.create().status_code,404)
        self.assertEqual(APIClient().post(f'/api/cobros/monthly/{self.charge_id}/orden-flow/',{},format='json').status_code,401)
        self.assertFalse(self.gateway.calls)

    def test_zero_scholarship_and_scheduled_extra_cannot_create_payable_order(self):
        from .models import MonthlyCharge
        MonthlyCharge.objects.filter(pk=self.charge_id).update(amount=0,base_amount=0)
        self.assertEqual(self.create().status_code,409)
        row=ExtraordinaryCharge.objects.create(student=self.student,concept='Futuro',concept_key='futuro',purpose='other',
            period=timezone.localdate().replace(day=1),amount=5000,reason='Ficticio',timing='next_month',
            collection_month=timezone.localdate().replace(year=2027,month=1,day=1),
            due_date=timezone.localdate().replace(year=2027,month=1,day=5),issued_by=self.root,
            request_id=uuid4(),payload_digest='a'*64)
        self.assertEqual(self.create(kind='extraordinary',charge_id=row.pk).status_code,409)
        self.assertFalse(self.gateway.calls)

    def test_disabled_creation_does_not_reserve_or_call_provider(self):
        with override_settings(FLOW_ENABLED=False):
            self.assertEqual(self.create().status_code,503)
            self.assertEqual(self.create(person=self.teacher).status_code,403)
            self.assertEqual(self.create(person=self.root).status_code,403)
        self.assertFalse(FlowOrder.objects.exists());self.assertFalse(self.gateway.calls)

    def test_timeout_reserves_unknown_and_retries_never_create_again(self):
        self.gateway.error=FlowError('connection_unconfirmed')
        request=str(uuid4())
        response=self.create(request_id=request)
        self.assertEqual(response.status_code,202)
        self.assertEqual(response.data['order']['state'],'unknown')
        self.assertIsNone(response.data['order']['checkout_url'])
        self.gateway.error=None
        self.assertEqual(self.create(request_id=request).status_code,202)
        self.assertEqual(self.create().status_code,202)
        self.assertEqual(len(self.gateway.calls),1)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_rejected_creation_records_safe_diagnostic_and_keeps_intent_blocked(self):
        self.gateway.error=FlowError('provider_rejected',http_status=400,provider_code='501')
        response=self.create()
        self.assertEqual(response.status_code,202)
        self.assertEqual(response.data['order']['state'],'unknown')
        latest=FlowOrderEvent.objects.order_by('-id').first()
        self.assertEqual((latest.action,latest.code),('creation_unconfirmed','provider_rejected:h400:f501'))
        self.assertNotIn('501',str(response.data))
        self.assertEqual(self.create().status_code,202)
        self.assertEqual(len(self.gateway.calls),1)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_other_authorized_guardian_cannot_start_second_order_or_obtain_first_email_or_link(self):
        Guardianship.objects.create(student=self.student,guardian=self.other,kind='secondary',can_pay=True)
        self.create()
        self.assertEqual(self.create(person=self.other).status_code,409)
        row=FlowOrder.objects.get()
        response=self.client_for(self.other).get(f'/api/pagos/flow/ordenes/{row.pk}/',secure=True)
        self.assertEqual(response.status_code,200)
        self.assertIsNone(response.data['order']['checkout_url'])
        self.assertNotIn(row.payer_email,str(response.data))
        self.assertEqual(len(self.gateway.calls),1)

    def test_explicit_email_creation_rejection_allows_corrected_email_with_new_receipt(self):
        self.gateway.error=FlowError('provider_rejected',http_status=400,provider_code='1620')
        request=str(uuid4())
        response=self.create(request_id=request)
        self.assertEqual(response.status_code,201)
        self.assertEqual(response.data['order']['state'],'rejected')
        self.assertIn('correo válido',response.data['order']['state_name'])
        first=FlowOrder.objects.get()
        self.assertFalse(first.active)
        self.assertEqual(first.events.last().action,'creation_rejected')
        self.assertTrue(self.verify(first).data['verification_confirmed'])
        self.assertFalse(self.gateway.queries)
        self.assertEqual(self.create(request_id=request).data['order']['id'],str(first.pk))
        self.assertEqual(len(self.gateway.calls),1)
        self.gateway.error=None
        self.assertEqual(self.create(email='corrected@example.invalid').data['order']['state'],'pending')
        self.assertEqual(FlowOrder.objects.count(),2)
        self.assertEqual(len(self.gateway.calls),2)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_email_code_from_status_lookup_does_not_release_unknown_creation(self):
        self.gateway.error=FlowError('connection_unconfirmed')
        self.create()
        self.gateway.status_error=FlowError('provider_rejected',http_status=400,provider_code='1620')
        self.assertEqual(self.verify().data['order']['state'],'unknown')
        self.assertTrue(FlowOrder.objects.get().active)
        self.assertEqual(self.create().status_code,202)
        self.assertEqual(len(self.gateway.calls),1)

    def test_email_creation_error_never_downgrades_early_verified_payment(self):
        original=self.gateway.create_payment
        def early_callback(*args):
            result=original(*args)
            self.gateway.status=2
            nonce=parse_qs(urlsplit(args[3]).query)['nonce'][0]
            self.assertEqual(self.callback(token=result['token'],nonce=nonce).status_code,200)
            raise FlowError('provider_rejected',http_status=400,provider_code='1620')
        with patch.object(self.gateway,'create_payment',side_effect=early_callback):
            self.assertEqual(self.create().data['order']['state'],'paid')
        self.assertEqual(PaymentCredit.objects.count(),1)

    def legacy_rejected_creation(self):
        self.gateway.error=FlowError('provider_rejected')
        self.create()
        order=FlowOrder.objects.get()
        # Before 1740732 creation failures used the verification action name.
        order.events.filter(action='creation_unconfirmed').update(action='verification_unconfirmed')
        return order

    def test_legacy_email_review_is_admin_only_preserves_history_and_allows_new_attempt(self):
        order=self.legacy_rejected_creation()
        for actor in (self.guardian,self.teacher):
            with self.assertRaises(PermissionDenied):
                review_legacy_email_rejection(actor,order.pk,'a'*64)
        self.assertEqual(review_legacy_email_rejection(self.root,order.pk,'a'*64).state,'rejected')
        self.assertTrue(order.events.filter(code='provider_rejected').exists())
        self.assertTrue(order.events.filter(action='admin_email_review',code__contains=f'actor:{self.root.pk}:').exists())
        count=order.events.count()
        review_legacy_email_rejection(self.root,order.pk,'a'*64)
        self.assertEqual(order.events.count(),count)
        self.gateway.error=None
        self.assertEqual(self.create(email='corrected@example.invalid').status_code,201)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_legacy_review_rejects_pending_timeout_and_verified_payment(self):
        self.create()
        order=FlowOrder.objects.get()
        with self.assertRaises(SessionConflict):
            review_legacy_email_rejection(self.root,order.pk,'a'*64)
        FlowOrder.objects.filter(pk=order.pk).update(state='unknown',flow_id=None,token=None,checkout_url='')
        order.events.filter(action='created').update(action='verification_unconfirmed',code='connection_unconfirmed')
        with self.assertRaises(SessionConflict):
            review_legacy_email_rejection(self.root,order.pk,'a'*64)
        self.gateway.status=2
        self.assertEqual(self.verify().data['order']['state'],'paid')
        with self.assertRaises(SessionConflict):
            review_legacy_email_rejection(self.root,order.pk,'a'*64)
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_review_command_previews_without_writes_and_requires_explicit_apply_confirmation(self):
        order=self.legacy_rejected_creation()
        evidence=json.dumps({'environment':'sandbox','http_status':400,'flow_code':'1620',
            'app_ledger_modified':False,'payment_sent':False,
            'safe_message':'The userEmail: [oculto] is not valid.'}).encode()
        options={'actor':self.root.username,'order_id':order.pk,'evidence':'private-report.json','stdout':io.StringIO()}
        before=list(order.events.values_list('action','code'))
        with patch('club.management.commands.review_flow_email_rejection.Path.read_bytes',return_value=evidence):
            call_command('review_flow_email_rejection',**options)
            order.refresh_from_db()
            self.assertEqual(order.state,'unknown')
            self.assertEqual(list(order.events.values_list('action','code')),before)
            with self.assertRaises(CommandError):
                call_command('review_flow_email_rejection',apply=True,**options)
            call_command('review_flow_email_rejection',apply=True,confirmed_no_order_in_panel=True,**options)
        order.refresh_from_db()
        self.assertEqual(order.state,'rejected')
        self.assertTrue(order.events.filter(code__contains=hashlib.sha256(evidence).hexdigest()[:32]).exists())

    def test_revoking_faculty_or_deactivating_user_hides_receipt_and_link(self):
        self.create();row=FlowOrder.objects.get()
        self.link.can_pay=False;self.link.save(update_fields=['can_pay'])
        self.assertEqual(self.verify().status_code,404)
        self.assertEqual(self.client_for(self.guardian).get(f'/api/pagos/flow/ordenes/{row.pk}/').status_code,404)
        User.objects.filter(pk=self.guardian.pk).update(is_active=False)
        self.assertEqual(self.create().status_code,401)

    def test_expiry_does_not_assume_cancellation_or_allow_new_order(self):
        self.create();FlowOrder.objects.update(expires_at=timezone.now()-timedelta(minutes=1))
        response=self.create()
        self.assertEqual(response.status_code,200)
        self.assertIsNone(response.data['order']['checkout_url'])
        self.assertEqual(FlowOrder.objects.get().state,'pending')
        self.assertEqual(len(self.gateway.calls),1)

    def test_verified_payment_credits_once_and_removes_debt_from_summary(self):
        self.create();self.gateway.status=2
        response=self.verify()
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['order']['state'],'paid')
        self.assertEqual(PaymentCredit.objects.get().amount,30000)
        self.assertEqual(self.verify().status_code,200)
        self.assertEqual(PaymentCredit.objects.count(),1)
        statement=self.client_for(self.guardian).get('/api/mensualidades/')
        self.assertEqual(statement.data['summary']['payable_amount'],0)
        self.assertEqual(statement.data['results'][0]['status_name'],'Pagado en pruebas')
        self.assertFalse(statement.data['results'][0]['payable'])
        self.assertEqual(self.create().status_code,409)

    def test_tampered_or_unknown_callback_nonce_never_contacts_provider(self):
        self.create()
        self.assertEqual(self.callback(nonce='bad-nonce-which-is-long-enough').status_code,404)
        self.assertFalse(self.gateway.queries)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_callback_token_is_only_a_notification_and_is_verified_before_credit(self):
        self.create();self.gateway.status=1
        self.assertEqual(self.callback().status_code,200)
        self.assertFalse(PaymentCredit.objects.exists())
        self.gateway.status=2
        self.assertEqual(self.callback().status_code,200)
        self.assertEqual(self.callback().status_code,200)
        self.assertEqual(PaymentCredit.objects.count(),1)
        self.assertEqual(FlowOrderEvent.objects.filter(action='verified_paid').count(),1)

    def test_browser_return_and_get_never_credit_even_with_success_parameters(self):
        self.create();row=FlowOrder.objects.get();self.gateway.status=2
        response=APIClient().post('/pagos/flow/retorno/?status=paid',{'token':row.token})
        self.assertEqual(response.status_code,200)
        self.assertNotIn(row.token,response.content.decode())
        self.client_for(self.guardian).get(f'/api/pagos/flow/ordenes/{row.pk}/')
        self.assertFalse(self.gateway.queries)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_mismatched_amount_reference_or_provider_order_is_quarantined(self):
        self.create();self.gateway.status=2
        for mismatch in ({'amount':1},{'reference':str(uuid4())},{'flow_id':9999}):
            self.gateway.overrides=mismatch
            result=self.verify()
            self.assertEqual(result.status_code,202)
            self.assertEqual(result.data['order']['state'],'review')
            self.assertFalse(PaymentCredit.objects.exists())

    def test_verification_timeout_never_marks_paid_rejected_or_cancelled(self):
        self.create();self.gateway.status_error=FlowError('connection_unconfirmed')
        self.assertEqual(self.verify().status_code,202)
        self.assertEqual(FlowOrder.objects.get().state,'pending')
        self.assertFalse(PaymentCredit.objects.exists())
        self.assertEqual(self.callback().status_code,503)

    def test_changed_merchant_key_does_not_query_or_credit_other_account(self):
        self.create();self.gateway.api_key='different-commerce-key-123456789'
        self.assertEqual(self.verify().status_code,202)
        self.assertFalse(self.gateway.queries)
        self.assertFalse(PaymentCredit.objects.exists())

    def test_provider_rejection_allows_new_receipt_but_original_receipt_stays_original(self):
        request=str(uuid4());self.create(request_id=request);first=FlowOrder.objects.get()
        self.gateway.status=3;self.verify()
        self.assertEqual(FlowOrder.objects.get().state,'rejected')
        self.assertEqual(self.create(request_id=request).data['order']['id'],str(first.pk))
        self.assertEqual(self.create().status_code,201)
        self.assertEqual(FlowOrder.objects.count(),2)

    def test_two_real_provider_payments_have_one_credit_and_preserve_excess(self):
        self.create();first=FlowOrder.objects.get();self.gateway.status=4;self.verify(first)
        self.create();second=FlowOrder.objects.exclude(pk=first.pk).get()
        self.gateway.status=2;self.verify(second);self.verify(first)
        first.refresh_from_db();second.refresh_from_db()
        self.assertEqual((first.state,second.state),('excess','paid'))
        self.assertEqual(PaymentCredit.objects.count(),1)
        self.assertEqual(PaymentCredit.objects.get().order,second)
        self.assertTrue(FlowOrderEvent.objects.filter(order=first,action='verified_excess').exists())

    def test_late_pending_or_rejected_reply_never_reverses_verified_credit(self):
        self.create();self.gateway.status=2;self.verify()
        self.gateway.status=1;self.verify()
        self.assertEqual(FlowOrder.objects.get().state,'paid')
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_audit_failure_rolls_back_credit_and_order_status(self):
        self.create();self.gateway.status=2
        with patch('club.flow_payments.event',side_effect=RuntimeError('Controlled audit failure')):
            with self.assertRaises(RuntimeError):self.verify()
        self.assertEqual(FlowOrder.objects.get().state,'pending')
        self.assertFalse(PaymentCredit.objects.exists())
        self.assertEqual(self.verify().status_code,200)

    def test_callback_can_arrive_before_create_response_without_downgrading_paid_state(self):
        original=self.gateway.create_payment
        def early_callback(*args):
            result=original(*args)
            self.gateway.status=2
            nonce=parse_qs(urlsplit(args[3]).query)['nonce'][0]
            response=self.callback(token=result['token'],nonce=nonce)
            self.assertEqual(response.status_code,200)
            return result
        with patch.object(self.gateway,'create_payment',side_effect=early_callback):
            response=self.create()
        self.assertEqual(response.data['order']['state'],'paid')
        self.assertIsNone(response.data['order']['checkout_url'])
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_lost_create_response_is_reconciled_by_reference_without_second_create(self):
        self.gateway.error=FlowError('connection_unconfirmed')
        self.create();self.gateway.error=None;self.gateway.status=2
        response=self.verify()
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['order']['state'],'paid')
        self.assertIsNone(self.gateway.queries[0][1])
        self.assertEqual(len(self.gateway.calls),1)
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_revocation_during_provider_request_preserves_order_but_never_returns_checkout(self):
        original=self.gateway.create_payment
        def revoke(*args):
            result=original(*args)
            Guardianship.objects.filter(pk=self.link.pk).update(can_pay=False)
            return result
        with patch.object(self.gateway,'create_payment',side_effect=revoke):
            response=self.create()
        self.assertEqual(response.status_code,404)
        self.assertEqual(FlowOrder.objects.get().state,'pending')
        self.assertFalse(PaymentCredit.objects.exists())

    def test_extraordinary_payment_uses_full_separate_concept_and_clears_only_its_balance(self):
        today=timezone.localdate()
        row=ExtraordinaryCharge.objects.create(student=self.student,concept='Ingreso autorizado',concept_key='ingreso autorizado',
            purpose='entry',period=today.replace(day=1),amount=11000,reason='Prueba autorizada',timing='immediate',
            collection_month=today.replace(day=1),due_date=today,issued_by=self.root,request_id=uuid4(),payload_digest='b'*64)
        self.assertEqual(self.create(kind='extraordinary',charge_id=row.pk).status_code,201)
        self.gateway.status=2;self.verify()
        credit=PaymentCredit.objects.get()
        self.assertEqual((credit.extraordinary_charge_id,credit.amount),(row.pk,11000))
        self.assertIsNone(credit.monthly_charge_id)
        statement=self.client_for(self.guardian).get('/api/mensualidades/')
        self.assertEqual(statement.data['summary']['payable_amount'],30000)
        self.assertEqual(next(item for item in statement.data['results'] if item['kind']=='extraordinary')['status'],'paid')

    def test_changed_debt_cannot_receive_credit_from_an_older_order_snapshot(self):
        self.create()
        from .models import MonthlyCharge
        MonthlyCharge.objects.filter(pk=self.charge_id).update(amount=20000)
        self.gateway.status=2
        self.assertEqual(self.verify().data['order']['state'],'review')
        self.assertFalse(PaymentCredit.objects.exists())

    def test_admin_can_supervise_without_checkout_link_and_teacher_cannot(self):
        self.create()
        response=self.client_for(self.root).get('/api/pagos/flow/ordenes/')
        self.assertEqual(response.status_code,200)
        self.assertIsNone(response.data['results'][0]['checkout_url'])
        self.assertNotIn('pagadora@example.invalid',str(response.data))
        self.assertEqual(self.client_for(self.teacher).get('/api/pagos/flow/ordenes/').status_code,403)
        order=FlowOrder.objects.get()
        detail=self.client_for(self.root).get(f'/api/pagos/flow/ordenes/{order.pk}/')
        self.assertTrue(detail.data['history'])
        self.assertEqual(detail.data['requested_by_id'],self.guardian.pk)
        own=self.client_for(self.guardian).get(f'/api/pagos/flow/ordenes/{order.pk}/')
        self.assertNotIn('history',own.data)
        self.assertNotIn('requested_by_id',own.data)

    def test_database_constraints_prevent_second_active_order_and_second_credit(self):
        self.create();order=FlowOrder.objects.get()
        with self.assertRaises(IntegrityError),transaction.atomic():
            FlowOrder.objects.create(monthly_charge_id=self.charge_id,requested_by=self.guardian,
                request_id=uuid4(),payload_digest='x'*64,amount=30000,merchant_digest='x'*64,
                payer_email='otra@example.invalid',callback_digest='x'*64,expires_at=order.expires_at)
        self.gateway.status=2;self.verify()
        with self.assertRaises(IntegrityError),transaction.atomic():
            PaymentCredit.objects.create(order=order,monthly_charge_id=self.charge_id,amount=30000)


class FlowPaymentConcurrencyTests(PaymentFixtures,TransactionTestCase):
    def setUp(self):self.prepare_payments()

    def parallel(self, function):
        barrier=Barrier(2)
        def run(index):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return function(index)
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run,range(2)))

    def test_two_concurrent_requests_create_one_provider_order(self):
        request=str(uuid4())
        results=self.parallel(lambda _:self.create(request_id=request).status_code)
        self.assertTrue(all(code in (200,201,202) for code in results),results)
        self.assertEqual(FlowOrder.objects.count(),1)
        self.assertEqual(len(self.gateway.calls),1)

    def test_concurrent_confirmations_apply_exactly_one_credit(self):
        self.create();self.gateway.status=2
        results=self.parallel(lambda _:self.callback().status_code)
        self.assertEqual(results,[200,200])
        self.assertEqual(PaymentCredit.objects.count(),1)
        self.assertEqual(FlowOrderEvent.objects.filter(action='verified_paid').count(),1)

    def test_two_different_guardians_cannot_create_two_provider_orders(self):
        Guardianship.objects.create(student=self.student,guardian=self.other,kind='secondary',can_pay=True)
        people=(self.guardian,self.other)
        results=self.parallel(lambda index:self.create(person=people[index]).status_code)
        self.assertIn(201,results)
        self.assertIn(409,results)
        self.assertEqual(FlowOrder.objects.count(),1)
        self.assertEqual(len(self.gateway.calls),1)

    def test_two_distinct_real_payments_confirmed_concurrently_preserve_one_credit_and_one_excess(self):
        self.create();first=FlowOrder.objects.get();self.gateway.status=4;self.verify(first)
        self.create();second=FlowOrder.objects.exclude(pk=first.pk).get();self.gateway.status=2
        orders=(first,second)
        results=self.parallel(lambda index:self.verify(orders[index]).status_code)
        self.assertEqual(results,[200,200])
        self.assertEqual(PaymentCredit.objects.count(),1)
        self.assertEqual(set(FlowOrder.objects.values_list('state',flat=True)),{'paid','excess'})
        self.assertEqual(FlowOrderEvent.objects.filter(action='verified_excess').count(),1)

    def test_intent_is_committed_before_outbound_request_and_no_financial_transaction_is_held(self):
        from django.db import connection
        import psycopg
        from config.render_database_access import connect_database
        original=self.gateway.create_payment
        def inspect(*args):
            self.assertFalse(connection.in_atomic_block)
            with connect_database(connection.settings_dict) as independent:
                self.assertEqual(independent.execute('SELECT count(*) FROM club_floworder WHERE id=%s',[args[0]]).fetchone()[0],1)
            return original(*args)
        with patch.object(self.gateway,'create_payment',side_effect=inspect):
            self.assertEqual(self.create().status_code,201)


@override_settings(**{**CONFIG,'FLOW_ENABLED':True})
class FlowPaymentClientTests(SimpleTestCase):
    def gateway(self, payload):
        opener=FakeOpener(json.dumps(payload).encode())
        return FlowSandboxClient(api_key=API_KEY,secret_key=SECRET,environment='sandbox',opener=opener),opener

    def test_creation_is_signed_form_post_with_fixed_server_callbacks_and_timeout(self):
        client,opener=self.gateway({'flowOrder':7,'token':'sandbox_token_0123456789','url':'https://sandbox.flow.cl/app/web/pay.php'})
        reference=str(uuid4())
        result=client.create_payment(reference,30000,'pagadora@example.invalid','https://club-ayuwn.onrender.com/callback/','https://club-ayuwn.onrender.com/return/')
        request=opener.requests[0][0]
        params=parse_qs(request.data.decode())
        self.assertEqual(request.method,'POST')
        self.assertEqual(request.full_url,'https://sandbox.flow.cl/api/payment/create')
        self.assertEqual((params['commerceOrder'],params['amount'],params['currency'],params['timeout']),
                         ([reference],['30000'],['CLP'],['1800']))
        self.assertNotIn(SECRET,request.data.decode())
        self.assertEqual(result['flow_id'],7)

    def test_creation_rejects_foreign_production_or_malformed_checkout_urls(self):
        for url in ('https://www.flow.cl/pay','http://sandbox.flow.cl/pay',
                    'https://sandbox.flow.cl.evil.invalid/pay','https://user@sandbox.flow.cl/pay',
                    'https://sandbox.flow.cl/pay?redirect=elsewhere','https://[malformed'):
            client,_=self.gateway({'flowOrder':7,'token':'sandbox_token_0123456789','url':url})
            with self.assertRaises(FlowError):client.create_payment('ref',1,'a@example.invalid','https://local/','https://local/')

    def test_status_rejects_wrong_currency_non_integer_amount_unknown_state_or_integrator_merchant(self):
        base={'flowOrder':7,'commerceOrder':'ref','currency':'CLP','amount':30000,'status':2,'merchantId':None}
        for extra in ({'currency':'UF'},{'amount':30000.5},{'amount':True},{'amount':'NaN'},
                      {'status':True},{'status':99},{'merchantId':'another-merchant'},{'flowOrder':True}):
            client,_=self.gateway({**base,**extra})
            with self.assertRaises(FlowError):client.payment_status('ref',token='sandbox_token_0123456789')

    def test_status_without_token_uses_stored_commerce_reference_and_discards_payer(self):
        client,opener=self.gateway({'flowOrder':7,'commerceOrder':'ref','currency':'CLP','amount':'30000.00',
                                    'status':2,'payer':'private@example.invalid'})
        result=client.payment_status('ref')
        url=urlsplit(opener.requests[0][0].full_url)
        self.assertEqual(url.path,'/api/payment/getStatusByCommerceId')
        self.assertEqual(parse_qs(url.query)['commerceId'],['ref'])
        self.assertNotIn('payer',result)

    def test_provider_diagnostic_keeps_numeric_code_but_never_message_or_credentials(self):
        payload=json.dumps({'code':501,'message':SECRET+' '+API_KEY+' private@example.invalid'}).encode()
        opener=FakeOpener(error=HTTPError('https://example.invalid/?'+API_KEY,400,'private',{},io.BytesIO(payload)))
        client=FlowSandboxClient(api_key=API_KEY,secret_key=SECRET,environment='sandbox',opener=opener)
        with self.assertRaises(FlowError) as raised:client.payment_status('ref')
        self.assertEqual(raised.exception.audit_code,'provider_rejected:h400:f501')
        for secret in (SECRET,API_KEY,'private@example.invalid'):
            self.assertNotIn(secret,raised.exception.audit_code)
            self.assertNotIn(secret,str(raised.exception))

    def test_provider_diagnostic_ignores_html_oversized_and_non_numeric_codes(self):
        for raw in (b'<html>rejected</html>',b'x'*4097,
                    json.dumps({'code':SECRET,'message':'private'}).encode(),
                    b'{"code":true}',b'{"code":{}}'):
            opener=FakeOpener(error=HTTPError('',403,'private',{},io.BytesIO(raw)))
            client=FlowSandboxClient(api_key=API_KEY,secret_key=SECRET,environment='sandbox',opener=opener)
            with self.assertRaises(FlowError) as raised:client.payment_status('ref')
            self.assertEqual(raised.exception.audit_code,'provider_rejected:h403')
