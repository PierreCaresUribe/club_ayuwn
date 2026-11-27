from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from django.db import close_old_connections, connections, IntegrityError, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User, UserRole
from config.time_display import club_timezone
from .models import FlowOrder, FlowOrderEvent, FlowExcessReviewEvent, PaymentCredit, PaymentRefund, PaymentRefundEvent
from .flow_payments import record_verified
from .tests_payment_refunds import RefundFixtures


class ExcessFixtures(RefundFixtures):
    def prepare_excess(self):
        self.prepare_refunds()
        self.excess = FlowOrder.objects.create(monthly_charge_id=self.charge_id, requested_by=self.guardian,
            request_id=uuid4(), payload_digest='a'*64, amount=self.order.amount,
            merchant_digest=self.order.merchant_digest, payer_email='sandbox@example.invalid',
            callback_digest='b'*64, state='pending', active=False, flow_id=98765,
            expires_at=timezone.now()+timedelta(minutes=30))
        self.confirmation = {'reference':str(self.excess.pk),'amount':self.excess.amount,'flow_id':98765,'status':2}
        record_verified(self.excess.pk,self.confirmation)
        self.excess.refresh_from_db()
        assert self.excess.state == 'excess'

    def case_url(self, identifier=None):
        return f'/api/pagos/flow/{identifier or self.excess.pk}/conciliacion/'

    def read_case(self, person=None, **query):
        return self.client_for(person or self.root).get(self.case_url(),query,secure=True)

    def review(self, person=None, body=None, identifier=None):
        return self.client_for(person or self.root).post(self.case_url(identifier)+'revisiones/',
            body or {'request_id':str(uuid4()),'note':'Comprobado excedente; devolución en seguimiento.'},format='json',secure=True)

    def return_excess(self, person=None, body=None, identifier=None):
        return self.client_for(person or self.root).post(self.case_url(identifier)+'devoluciones/',
            self.body() if body is None else body,format='json',secure=True)


class ExcessTests(ExcessFixtures, TestCase):
    def setUp(self): self.prepare_excess()

    def test_follow_up_does_not_resolve_case_or_change_original_credit(self):
        original = PaymentCredit.objects.values().get()
        self.assertEqual(self.review().status_code,201)
        case = self.read_case()
        self.assertEqual(case.status_code,200)
        self.assertEqual(case['Cache-Control'],'no-store')
        self.assertFalse(case.data['summary']['closed'])
        self.assertEqual(case.data['reviews']['count'],1)
        self.assertEqual(PaymentCredit.objects.values().get(),original)

    def test_partial_then_total_closes_case_preserving_payment_and_credit(self):
        payment = PaymentCredit.objects.values().get()
        orders = list(FlowOrder.objects.order_by('pk').values())
        self.assertEqual(self.return_excess().status_code,201)
        case = self.read_case().data
        self.assertEqual(case['summary']['remaining_amount'],20000)
        self.assertFalse(case['summary']['closed'])
        self.assertEqual(self.return_excess(body=self.body(amount=20000,reference='123457',expected_refunded_amount=10000)).status_code,201)
        case = self.read_case().data
        self.assertTrue(case['summary']['closed'])
        self.assertEqual(case['summary']['remaining_amount'],0)
        self.assertEqual(case['refunds']['count'],2)
        self.assertEqual(PaymentRefundEvent.objects.count(),2)
        self.assertEqual(PaymentCredit.objects.values().get(),payment)
        self.assertEqual(list(FlowOrder.objects.order_by('pk').values()),orders)
        self.assertEqual(self.review().status_code,409)

    def test_completed_case_leaves_attention_list_but_remains_in_all_and_excess(self):
        self.assertEqual(self.return_excess(body=self.body(amount=30000)).status_code,201)
        client = self.client_for(self.root)
        for state in ('all','excess'):
            listed = client.get('/api/pagos/flow/ordenes/',{'state':state},secure=True).data['results']
            self.assertIn(str(self.excess.pk),[row['id'] for row in listed])
        listed = client.get('/api/pagos/flow/ordenes/',{'state':'attention'},secure=True).data['results']
        self.assertNotIn(str(self.excess.pk),[row['id'] for row in listed])

    def test_zero_gateway_calls_and_callback_repetition_cannot_recredit(self):
        before = (len(self.gateway.calls),len(self.gateway.queries))
        self.review(); self.return_excess(body=self.body(amount=30000)); self.read_case()
        record_verified(self.excess.pk,self.confirmation)
        self.assertEqual((len(self.gateway.calls),len(self.gateway.queries)),before)
        self.assertEqual(PaymentCredit.objects.count(),1)
        self.assertTrue(self.read_case().data['summary']['closed'])

    def test_refund_replay_and_cross_endpoint_uuid_do_not_duplicate(self):
        body = self.body()
        first = self.return_excess(body=body); second = self.return_excess(body=body)
        self.assertEqual((first.status_code,second.status_code),(201,200))
        self.assertEqual(first.data['refund'],second.data['refund'])
        self.assertEqual(self.return_excess(body={**body,'reason':'Otro motivo'}).status_code,409)
        self.assertEqual(self.refund(body=body).status_code,409)
        self.assertEqual(PaymentRefund.objects.count(),1)

    def test_review_replay_and_cross_order_identifier_conflict(self):
        body = {'request_id':str(uuid4()),'note':'Revisión administrativa de prueba.'}
        self.assertEqual(self.review(body=body).status_code,201)
        self.assertEqual(self.review(body=body).status_code,200)
        self.assertEqual(self.review(body={**body,'note':'Cambió'}).status_code,409)
        self.assertEqual(self.review(body=body,identifier=self.order.pk).status_code,409)
        self.assertEqual(FlowExcessReviewEvent.objects.count(),1)

    def test_refund_reference_is_unique_across_credited_and_excess_payments(self):
        self.assertEqual(self.refund().status_code,201)
        self.assertEqual(self.return_excess(body=self.body(reference='000123456')).status_code,409)
        self.assertEqual(self.return_excess(body=self.body(reference='2')).status_code,201)
        self.assertEqual(self.refund(body=self.body(reference='0002',expected_refunded_amount=10000)).status_code,409)

    def test_amount_budget_and_stale_summary_enforced(self):
        self.assertEqual(self.return_excess().status_code,201)
        self.assertEqual(self.return_excess(body=self.body(reference='2')).status_code,409)
        self.assertEqual(self.return_excess(body=self.body(reference='2',expected_refunded_amount=10000,amount=20001)).status_code,400)
        self.assertEqual(PaymentRefund.objects.count(),1)

    def test_strict_fields_and_manual_verification_required(self):
        today = timezone.localdate(timezone=club_timezone())
        for changes in ({'verified_completed':False},{'verified_completed':'true'}, {'amount':True},
            {'amount':0},{'amount':1.5},{'reference':'https://example.invalid/token'}, {'reference':'0'},
            {'refunded_on':(today+timedelta(days=1)).isoformat()},
            {'refunded_on':(today-timedelta(days=1)).isoformat()}, {'reason':' '}, {'environment':'production'},
            {'actor_id':self.root.pk}, {'token':'secret'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.return_excess(body=self.body(**changes)).status_code,400)
        self.assertEqual(self.review(body={'request_id':str(uuid4()),'note':' '}).status_code,400)
        self.assertFalse(PaymentRefund.objects.exists())

    def test_only_active_root_can_read_or_record(self):
        for person in (self.guardian,self.teacher,self.other):
            self.assertEqual(self.read_case(person).status_code,403)
            self.assertEqual(self.review(person).status_code,403)
            self.assertEqual(self.return_excess(person).status_code,403)
        self.assertEqual(APIClient().get(self.case_url(),secure=True).status_code,401)
        from .flow_excess import record_review
        from rest_framework.exceptions import PermissionDenied
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            record_review(self.root,self.excess.pk,{'request_id':uuid4(),'note':'Prueba'})

    def test_non_excess_or_unverified_cases_are_rejected(self):
        self.assertEqual(self.review(identifier=self.order.pk).status_code,409)
        self.assertEqual(self.return_excess(identifier=self.order.pk).status_code,409)
        for state in ('pending','unknown','review','cancelled'):
            FlowOrder.objects.filter(pk=self.excess.pk).update(state=state)
            self.assertEqual(self.read_case().status_code,409)
        FlowOrder.objects.filter(pk=self.excess.pk).update(state='excess')
        FlowOrderEvent.objects.filter(order=self.excess,action='verified_excess').delete()
        self.assertEqual(self.read_case().status_code,409)

    def test_guardian_summary_exposes_no_internal_notes_refs_or_contacts(self):
        self.review(body={'request_id':str(uuid4()),'note':'Nota interna de conciliación'})
        self.return_excess(body=self.body(reason='Motivo administrativo reservado'))
        detail = self.client_for(self.guardian).get(f'/api/pagos/flow/ordenes/{self.excess.pk}/',secure=True)
        self.assertEqual(detail.status_code,200)
        text = detail.content.decode()
        for private in ('Nota interna','Motivo administrativo','123456','sandbox@example.invalid','callback_digest'):
            self.assertNotIn(private,text)
        self.assertEqual(detail.data['order']['excess_resolution']['refunded_amount'],10000)
        history = self.client_for(self.guardian).get('/api/pagos/historial/',secure=True)
        self.assertNotIn(str(self.excess.pk),history.content.decode())

    def test_database_requires_exactly_one_refund_source(self):
        self.return_excess()
        row = PaymentRefund.objects.get()
        values = {field:getattr(row,field) for field in ('amount','environment','refunded_on','reason','recorded_by')}
        for sources in ({},{'payment_id':PaymentCredit.objects.get().pk,'excess_order':self.excess}):
            with self.assertRaises(IntegrityError),transaction.atomic():
                PaymentRefund.objects.create(**values,**sources,request_id=uuid4(),payload_digest='a'*64,
                    reference='2',reference_key='2')


class ExcessConcurrencyTests(ExcessFixtures,TransactionTestCase):
    def setUp(self):
        self.prepare_excess()
        self.root2 = User.objects.create_user(username='elena.vega',role=UserRole.SUPER_ADMIN)

    def together(self, first, second):
        barrier = Barrier(2)
        def run(item):
            actor, credited, body = item
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                client = APIClient(); client.force_authenticate(actor)
                url = (f'/api/pagos/flow/{self.order.pk}/devoluciones/' if credited
                       else self.case_url()+'devoluciones/')
                return client.post(url,body,format='json',secure=True).status_code
            finally: connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run,(first,second)))

    def test_concurrent_returns_do_not_exceed_original_amount(self):
        self.assertEqual(sorted(self.together((self.root,False,self.body(amount=20000)),
            (self.root2,False,self.body(amount=20000,reference='2')))),[201,409])
        self.assertEqual(sum(PaymentRefund.objects.values_list('amount',flat=True)),20000)
        self.assertEqual(PaymentCredit.objects.count(),1)

    def test_same_provider_reference_cannot_be_used_in_two_refund_contexts_concurrently(self):
        self.assertEqual(sorted(self.together((self.root,False,self.body()),
            (self.root2,True,self.body(reference='000123456')))),[201,409])
        self.assertEqual(PaymentRefund.objects.count(),1)
