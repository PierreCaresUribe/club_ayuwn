from datetime import datetime, timezone as dt_timezone
from uuid import uuid4

from django.test import TestCase
from rest_framework.test import APIClient

from .models import PaymentCredit, Guardianship, ExtraordinaryCharge, FlowOrder
from .payment_history import payment_data, payment_rows
from .tests_bank_transfers import TransferFixtures


class PaymentHistoryTests(TransferFixtures, TestCase):
    def setUp(self):
        self.prepare_payments()
        self.bank=self.legacy_transfer().data['transfer']
        self.extra_charge=self.extra(amount=12000)
        self.create(kind='extraordinary',charge_id=self.extra_charge.pk)
        self.order=FlowOrder.objects.get()
        self.gateway.status=2;self.verify(self.order)

    def listing(self,person=None,**query):
        return self.client_for(person or self.guardian).get('/api/pagos/historial/',query,secure=True)

    def detail(self,source='transfer',identifier=None,person=None,**query):
        return self.client_for(person or self.guardian).get(
            f"/api/pagos/historial/{source}/{identifier or self.bank['id']}/",query,secure=True)

    def test_both_sources_share_readonly_history_without_extra_payments_or_provider_calls(self):
        before=(PaymentCredit.objects.count(),len(self.gateway.calls),len(self.gateway.queries))
        response=self.listing()
        self.assertEqual(response.status_code,200);self.assertEqual(response.data['count'],2)
        self.assertEqual({row['source'] for row in response.data['results']},{'flow','transfer'})
        self.assertTrue(all(row['status']=='paid' and row['is_test'] for row in response.data['results']))
        self.assertEqual(response['Cache-Control'],'no-store')
        self.detail();self.detail(source='flow',identifier=self.order.pk)
        self.assertEqual((PaymentCredit.objects.count(),len(self.gateway.calls),len(self.gateway.queries)),before)

    def test_private_bank_reference_only_in_admin_detail_never_guardian_or_lists(self):
        admin=self.detail(person=self.root)
        self.assertEqual(admin.data['payment']['bank_reference'],'DEMO-BANCO-12345')
        guardian=self.detail()
        self.assertNotIn('bank_reference',guardian.data['payment'])
        self.assertNotIn('DEMO-BANCO-12345',str(self.listing(person=self.root).data))
        self.assertNotIn('DEMO-BANCO-12345',str(self.listing().data))
        self.assertEqual(guardian.data['payment']['registered_by_name'],'Administración')

    def test_no_provider_secrets_contacts_or_hashes_in_any_history_response(self):
        for response in (self.listing(),self.listing(person=self.root),self.detail(),
                         self.detail(source='flow',identifier=self.order.pk,person=self.root)):
            text=str(response.data)
            for key in ('checkout_url','callback_digest','merchant_digest','payer_email','payload_digest','token'):
                self.assertNotIn(key,text)
            self.assertNotIn(self.order.token,text)

    def test_unrelated_guardian_cannot_list_or_read_another_payment_by_uuid(self):
        self.assertEqual(self.listing(person=self.other).data['count'],0)
        self.assertEqual(self.detail(person=self.other).status_code,404)
        self.assertEqual(self.detail(source='flow',identifier=self.order.pk,person=self.other).status_code,404)
        self.assertEqual(self.listing(person=self.other,student_id=self.student.pk).status_code,404)

    def test_revocation_with_same_valid_session_removes_list_and_detail(self):
        client=self.client_for(self.guardian)
        self.assertEqual(client.get('/api/pagos/historial/',secure=True).data['count'],2)
        Guardianship.objects.filter(pk=self.link.pk).update(can_pay=False)
        self.assertEqual(client.get('/api/pagos/historial/',secure=True).data['count'],0)
        self.assertEqual(client.get(f"/api/pagos/historial/transfer/{self.bank['id']}/",secure=True).status_code,404)

    def test_revoked_and_future_guardianships_do_not_grant_history(self):
        from django.utils import timezone
        from datetime import timedelta
        Guardianship.objects.filter(pk=self.link.pk).update(starts_at=timezone.now()-timedelta(days=2),
                                                          ends_at=timezone.now()-timedelta(days=1))
        self.assertEqual(self.listing().data['count'],0)
        Guardianship.objects.filter(pk=self.link.pk).update(ends_at=None,starts_at=timezone.now()+timedelta(days=1))
        self.assertEqual(self.detail().status_code,404)

    def test_teacher_and_anonymous_are_denied_and_history_has_no_writes(self):
        self.assertEqual(self.listing(person=self.teacher).status_code,403)
        self.assertEqual(self.detail(person=self.teacher).status_code,403)
        self.assertEqual(APIClient().get('/api/pagos/historial/',secure=True).status_code,401)
        client=self.client_for(self.root)
        self.assertEqual(client.post('/api/pagos/historial/',{},format='json',secure=True).status_code,405)
        self.assertEqual(client.delete(f"/api/pagos/historial/transfer/{self.bank['id']}/",secure=True).status_code,405)

    def test_history_filters_name_and_collection_target_without_sql_wildcards(self):
        self.assertEqual(self.listing(search=self.student.display_name).data['count'],2)
        self.assertEqual(self.listing(search="%_' OR 1=1").data['count'],0)
        self.assertEqual(self.listing(student_id=self.student.pk).data['count'],2)

    def test_month_filter_is_registration_month_in_club_timezone_not_received_date(self):
        PaymentCredit.objects.all().update(created_at=datetime(2026,12,1,1,tzinfo=dt_timezone.utc))
        self.assertEqual(self.listing(month='2026-11').data['count'],2)
        self.assertEqual(self.listing(month='2026-12').data['count'],0)
        self.assertEqual(self.listing(month='9999-12').status_code,200)

    def test_invalid_filters_source_and_unknown_payment_fail_safely(self):
        for query in ({'month':'2026-13'},{'page':0},{'role':'super_admin'}):
            self.assertEqual(self.listing(**query).status_code,400)
        self.assertEqual(self.detail(source='cash').status_code,404)
        self.assertEqual(self.detail(identifier=uuid4()).status_code,404)
        self.assertEqual(self.detail(role='super_admin').status_code,400)

    def test_pending_orders_without_credit_are_not_presented_as_paid(self):
        original=self.extra_charge
        row=ExtraordinaryCharge.objects.get(pk=original.pk)
        row.pk=uuid4();row.request_id=uuid4();row.concept_key='otro concepto';row.save(force_insert=True)
        self.gateway.status=1
        pending=self.create(kind='extraordinary',charge_id=row.pk).data['order']
        self.assertEqual(self.listing().data['count'],2)
        self.assertEqual(self.detail(source='flow',identifier=pending['id']).status_code,404)

    def test_serializing_guardian_results_is_one_query_with_only_public_order_environment(self):
        rows=payment_rows(self.guardian)
        query=str(rows.query)
        self.assertIn('"environment"',query)
        for field in ('"token"','"checkout_url"','"payer_email"','"merchant_digest"','"callback_digest"'):
            self.assertNotIn(field,query)
        with self.assertNumQueries(1):
            data=[payment_data(row,self.guardian) for row in rows]
        self.assertEqual(len(data),2)

    def test_pagination_uses_stable_order_and_never_repeats_a_source(self):
        # Additional immutable synthetic credits, only in the disposable test DB.
        from .models import BankTransfer
        from django.utils import timezone
        for index in range(19):
            extra=ExtraordinaryCharge.objects.get(pk=self.extra_charge.pk)
            extra.pk=uuid4();extra.request_id=uuid4();extra.concept_key=f'concepto {index}';extra.save(force_insert=True)
            transfer=BankTransfer.objects.create(amount=extra.amount,reference=f'DEMO-{index}',
                reference_key=f'DEMO-{index}',received_on=timezone.localdate(),verified_by=self.root,
                request_id=uuid4(),payload_digest='d'*64)
            PaymentCredit.objects.create(transfer=transfer,extraordinary_charge=extra,amount=extra.amount)
        first=self.listing();second=self.listing(page=2)
        self.assertEqual((first.data['count'],len(first.data['results']),len(second.data['results'])),(21,20,1))
        ids=[(row['source'],row['id']) for row in first.data['results']+second.data['results']]
        self.assertEqual(len(set(ids)),21)
