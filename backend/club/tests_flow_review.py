from uuid import uuid4

from django.test import TestCase
from rest_framework.test import APIClient

from .models import FlowOrder, PaymentCredit
from .tests_flow_payments import PaymentFixtures


class FlowReviewTests(PaymentFixtures,TestCase):
    def setUp(self):self.prepare_payments()

    def listing(self,person=None,**filters):
        return self.client_for(person or self.root).get('/api/pagos/flow/ordenes/',filters,secure=True)

    def test_only_admin_lists_and_no_private_provider_fields_are_exposed(self):
        self.create();row=FlowOrder.objects.get()
        response=self.listing()
        self.assertEqual(response.status_code,200)
        item=response.data['results'][0]
        self.assertEqual(item['student_name'],self.student.display_name)
        self.assertEqual(item['concept'],'Mensualidad ordinaria')
        self.assertEqual(item['requested_by_name'],self.guardian.get_full_name() or 'Apoderado')
        for key in ('token','payer_email','merchant_digest','callback_digest','payload_digest'):
            self.assertNotIn(key,item)
        self.assertIsNone(item['checkout_url']);self.assertNotIn(row.token,str(response.data))
        for person in (self.guardian,self.teacher):self.assertEqual(self.listing(person=person).status_code,403)
        self.assertEqual(APIClient().get('/api/pagos/flow/ordenes/',secure=True).status_code,401)

    def test_attention_and_specific_filters_do_not_change_or_verify_orders(self):
        self.create();row=FlowOrder.objects.get()
        for state in ('creating','unknown','pending','review','excess','paid','rejected','cancelled'):
            FlowOrder.objects.filter(pk=row.pk).update(state=state)
            expected=1 if state in ('creating','unknown','pending','review','excess') else 0
            self.assertEqual(self.listing(state='attention').data['count'],expected)
            self.assertEqual(self.listing(state=state).data['count'],1)
        self.assertFalse(self.gateway.queries);self.assertFalse(PaymentCredit.objects.exists())
        self.assertEqual(len(self.gateway.calls),1)

    def test_filters_are_strict_and_search_is_limited_to_student_name(self):
        self.create()
        self.assertEqual(self.listing(state='all',search=self.student.display_name).data['count'],1)
        self.assertEqual(self.listing(search="%_' OR 1=1").data['count'],0)
        for query in ({'state':'refund'},{'page':0},{'amount':1}):
            self.assertEqual(self.listing(**query).status_code,400)

    def test_admin_detail_adds_names_but_guardian_receives_no_administrative_metadata(self):
        self.create();row=FlowOrder.objects.get()
        admin=self.client_for(self.root).get(f'/api/pagos/flow/ordenes/{row.pk}/',secure=True)
        own=self.client_for(self.guardian).get(f'/api/pagos/flow/ordenes/{row.pk}/',secure=True)
        self.assertEqual(admin.data['order']['student_name'],self.student.display_name)
        self.assertTrue(admin.data['history'])
        self.assertNotIn('requested_by_name',own.data['order']);self.assertNotIn('history',own.data)
        self.assertFalse(self.gateway.queries)

    def test_admin_recheck_records_one_verified_credit_without_new_provider_order(self):
        self.create();row=FlowOrder.objects.get()
        self.gateway.status=2
        self.assertTrue(self.verify(row,person=self.root).data['verification_confirmed'])
        self.assertTrue(self.verify(row,person=self.root).data['verification_confirmed'])
        self.assertEqual(PaymentCredit.objects.count(),1);self.assertEqual(len(self.gateway.calls),1)
        self.assertEqual(row.events.filter(action='admin_recheck',code=f'actor:{self.root.pk}').count(),2)

    def test_uncertain_verification_never_claims_success_or_releases_order(self):
        from .flow_client import FlowError
        self.create();row=FlowOrder.objects.get()
        self.gateway.status_error=FlowError('connection_unconfirmed')
        result=self.verify(row,person=self.root)
        self.assertEqual(result.status_code,202);self.assertFalse(result.data['verification_confirmed'])
        row.refresh_from_db();self.assertEqual(row.state,'pending');self.assertTrue(row.active)
        self.assertFalse(PaymentCredit.objects.exists());self.assertEqual(len(self.gateway.calls),1)

    def test_recheck_rejects_amount_reference_and_other_extra_input(self):
        self.create();row=FlowOrder.objects.get()
        for body in ({'amount':1},{'refund':True},{'reference':str(uuid4())}):
            result=self.client_for(self.root).post(f'/api/pagos/flow/ordenes/{row.pk}/consultar/',body,
                format='json',secure=True)
            self.assertEqual(result.status_code,400)
        self.assertFalse(self.gateway.queries)

    def test_current_role_is_rechecked_using_the_same_session(self):
        from accounts.models import User
        self.create();client=self.client_for(self.root)
        self.assertEqual(client.get('/api/pagos/flow/ordenes/',secure=True).status_code,200)
        User.objects.filter(pk=self.root.pk).update(role='teacher')
        self.assertEqual(client.get('/api/pagos/flow/ordenes/',secure=True).status_code,403)
