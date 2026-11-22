from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthSession, User, UserRole
from accounts.tokens import issue_access_token
from .models import Enrollment, MonthlyTariff, Student, TariffChange, TrainingGroup
from .tariffs import effective_tariff
from .tests_notices import NoticeFixtures


class TariffFixtures(NoticeFixtures):
    def configure(self, person=None, **changes):
        data = {'request_id': str(uuid4()), 'month': '2026-11', 'kind': 'group', 'target_id': self.a.pk,
            'amount': 30000, 'revision': 0, 'reason': 'Tarifa ficticia para demostración', **changes}
        return self.client_for(person or self.root).post('/api/tarifas/', data, format='json')

    def individual(self, **changes):
        return self.configure(**{'kind':'student', 'target_id':self.student.pk, 'amount':20000, **changes})


class TariffTests(TariffFixtures, TestCase):
    def setUp(self): self.people()

    def test_monthly_group_amount_server_audit_and_private_cache_headers(self):
        now = timezone.now(); result = self.configure()
        self.assertEqual(result.status_code, 201)
        row = MonthlyTariff.objects.get(); event = TariffChange.objects.get()
        self.assertEqual((row.group, row.month, row.amount, row.revision), (self.a, date(2026,11,1), 30000, 1))
        self.assertEqual((event.actor, event.before_amount, event.after_amount), (self.root, None, 30000))
        self.assertGreaterEqual(event.created_at, now); self.assertEqual(result['Cache-Control'], 'no-store')

    def test_individual_override_has_priority_and_zero_is_full_scholarship(self):
        self.configure(); self.individual()
        self.assertEqual(effective_tariff(self.student, date(2026,11,1))['amount'], 20000)
        self.assertEqual(self.individual(amount=0, revision=1).status_code, 201)
        preview = self.client_for(self.root).get(f'/api/tarifas/destino/student/{self.student.pk}/?month=2026-11').data
        self.assertEqual(preview['preview']['amount'], 0); self.assertEqual(preview['preview']['source'], 'student')
        self.assertEqual(MonthlyTariff.objects.get(student=self.student).amount, 0)

    def test_removing_override_restores_group_and_retains_zero_history(self):
        self.configure(); self.configure(kind='student', target_id=self.student.pk, amount=0)
        self.assertEqual(self.individual(amount=None, revision=1).status_code, 201)
        row = MonthlyTariff.objects.get(student=self.student)
        self.assertIsNone(row.amount); self.assertEqual(row.revision, 2)
        self.assertEqual(effective_tariff(self.student, date(2026,11,1))['amount'], 30000)
        event = row.changes.get(revision=2)
        self.assertEqual((event.before_amount, event.after_amount), (0, None))
        self.assertEqual(self.individual(revision=2).status_code, 201)

    def test_months_and_groups_are_independent_with_no_implicit_carry_forward(self):
        self.configure(); self.configure(target_id=self.b.pk, amount=45000)
        self.configure(month='2026-12', amount=35000)
        self.assertEqual(effective_tariff(self.student, date(2026,11,1))['amount'], 30000)
        self.assertEqual(effective_tariff(self.second, date(2026,11,1))['amount'], 45000)
        self.assertEqual(effective_tariff(self.student, date(2027,1,1))['source'], 'missing')

    def test_old_audit_snapshots_and_other_month_survive_amount_change(self):
        self.configure(); self.configure(month='2026-12', amount=45000)
        self.configure(revision=1, amount=40000)
        row = MonthlyTariff.objects.get(group=self.a, month=date(2026,11,1))
        self.assertEqual(list(row.changes.order_by('revision').values_list('before_amount','after_amount')), [(None,30000),(30000,40000)])
        self.assertEqual(MonthlyTariff.objects.get(group=self.a, month=date(2026,12,1)).amount, 45000)

    def test_teacher_guardian_and_financial_faculty_cannot_read_or_write_tariffs(self):
        self.configure(); row = MonthlyTariff.objects.get()
        self.link.can_pay = True; self.link.save(update_fields=['can_pay'])
        for person in (self.teacher, self.guardian, self.other):
            client = self.client_for(person)
            for path in ('/api/tarifas/', '/api/tarifas/opciones/', f'/api/tarifas/{row.pk}/historial/', f'/api/tarifas/destino/student/{self.student.pk}/'):
                response = client.get(path); self.assertEqual(response.status_code, 403)
                self.assertEqual(response['Cache-Control'], 'no-store'); self.assertNotIn('amount', response.data)
            self.assertEqual(self.configure(person, revision=1).status_code, 403)
        self.assertEqual(TariffChange.objects.count(), 1)

    def test_anonymous_and_revoked_admin_session_denied(self):
        self.assertEqual(APIClient().get('/api/tarifas/').status_code, 401)
        self.root.is_active = False; self.root.save(update_fields=['is_active'])
        self.assertEqual(self.configure().status_code, 401)
        self.assertFalse(MonthlyTariff.objects.exists())

    def test_lost_admin_role_rechecked_even_with_valid_jwt(self):
        User.objects.filter(pk=self.root.pk).update(role=UserRole.TEACHER)
        self.assertEqual(self.configure().status_code, 403)
        self.assertFalse(TariffChange.objects.exists())

    def test_revision_conflict_does_not_overwrite_or_add_audit(self):
        self.configure(); self.assertEqual(self.configure(amount=50000).status_code, 409)
        self.assertEqual(MonthlyTariff.objects.get().amount, 30000); self.assertEqual(TariffChange.objects.count(),1)

    def test_exact_retry_has_original_receipt_and_does_not_restore_previous_amount(self):
        request = str(uuid4()); self.configure(request_id=request)
        self.configure(amount=45000, revision=1)
        retry = self.configure(request_id=request)
        self.assertEqual(retry.status_code,200); self.assertTrue(retry.data['replayed'])
        self.assertEqual(retry.data['receipt']['amount'],30000)
        self.assertEqual(retry.data['tariff']['amount'],45000); self.assertEqual(TariffChange.objects.count(),2)

    def test_reused_request_with_changed_target_month_or_amount_conflicts(self):
        request = str(uuid4()); self.configure(request_id=request)
        for changes in ({'target_id': self.b.pk}, {'month':'2026-12'}, {'amount':45000}, {'reason':'Otro motivo'}):
            self.assertEqual(self.configure(request_id=request, **changes).status_code,409)
        self.assertEqual(MonthlyTariff.objects.count(),1)

    def test_strict_whole_clp_input_and_group_positive_but_student_zero(self):
        for amount in (-1, 0, None, 1.1, 1.0, True, '30000', 2147483648):
            self.assertEqual(self.configure(amount=amount).status_code,400)
        self.assertEqual(self.configure(kind='student', target_id=self.student.pk, amount=0).status_code,201)

    def test_invalid_month_and_forged_fields_rejected_without_writes(self):
        for month in ('2026-00','2026-13','2026-1','2026-11-01','1899-12',None):
            self.assertEqual(self.configure(month=month).status_code,400)
        for extra in ({'actor_id':self.teacher.pk},{'created_at':'2020-01-01'},{'status':'paid'}, {'currency':'USD'}, {'reason':'  '}):
            self.assertEqual(self.configure(**extra).status_code,400)
        self.assertFalse(MonthlyTariff.objects.exists())

    def test_audit_failure_rolls_back_configuration_and_update(self):
        with patch('club.tariffs.TariffChange.objects.create', side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError): self.configure()
        self.assertFalse(MonthlyTariff.objects.exists())
        self.configure()
        with patch('club.tariffs.TariffChange.objects.create', side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError): self.configure(amount=50000, revision=1)
        self.assertEqual(MonthlyTariff.objects.get().amount,30000); self.assertEqual(TariffChange.objects.count(),1)

    def test_history_is_paginated_and_keeps_real_actor_without_exposing_login(self):
        self.configure()
        for revision in range(1,22): self.configure(amount=30000+revision, revision=revision)
        row = MonthlyTariff.objects.get()
        result = self.client_for(self.root).get(f'/api/tarifas/{row.pk}/historial/').data
        self.assertEqual(result['count'],22); self.assertEqual(len(result['results']),20)
        self.assertEqual(result['results'][0]['actor_id'],self.root.pk)
        self.assertEqual(result['results'][0]['actor_name'],'Administración')
        self.assertNotIn(self.root.username, str(result))

    def test_search_and_options_are_paginated_without_profile_fields(self):
        Student.objects.bulk_create([Student(display_name=f'Ficha ficticia {n:02}') for n in range(25)])
        client = self.client_for(self.root)
        rows = client.get('/api/tarifas/opciones/?kind=student&search=Ficha').data
        self.assertEqual(rows['count'],25); self.assertEqual(len(rows['results']),20)
        self.assertEqual(set(rows['results'][0]), {'id','name'})
        self.assertEqual(len(client.get('/api/tarifas/opciones/?kind=student&search=Ficha&page=2').data['results']),5)
        self.individual()
        self.assertEqual(client.get('/api/tarifas/?month=2026-11&kind=student&search=Emilia').data['count'],1)
        self.assertEqual(client.get('/api/tarifas/?month=2026-12&kind=student').data['count'],0)

    def test_no_change_and_missing_target_do_not_create_receipts(self):
        self.assertEqual(self.individual(amount=None).status_code,409)
        self.configure(); self.assertEqual(self.configure(revision=1).status_code,409)
        self.assertEqual(self.configure(target_id=999999).status_code,404)
        self.assertEqual(TariffChange.objects.count(),1)

    def test_configuration_does_not_modify_sports_enrollment_or_permissions(self):
        students = list(Student.objects.order_by('pk').values())
        enrollments = list(Enrollment.objects.order_by('pk').values())
        self.configure(); self.individual(); self.configure(revision=1, amount=50000)
        self.assertEqual(list(Student.objects.order_by('pk').values()),students)
        self.assertEqual(list(Enrollment.objects.order_by('pk').values()),enrollments)
        self.link.refresh_from_db(); self.assertFalse(self.link.can_pay)

    def test_database_constraints_and_no_delete_or_patch_endpoints(self):
        self.configure(); row = MonthlyTariff.objects.get()
        for changes in ({'amount':0}, {'amount':None}, {'month':date(2026,11,2)}, {'student':self.student}, {'revision':0}):
            with self.assertRaises(IntegrityError), transaction.atomic(): MonthlyTariff.objects.filter(pk=row.pk).update(**changes)
        with self.assertRaises(IntegrityError), transaction.atomic(): MonthlyTariff.objects.create(group=self.a,month=row.month,amount=45000,updated_at=timezone.now())
        self.assertEqual(self.client_for(self.root).delete('/api/tarifas/').status_code,405)
        self.assertEqual(self.client_for(self.root).patch('/api/tarifas/',{},format='json').status_code,405)
        self.assertEqual(TariffChange.objects.count(),1)


class TariffConcurrencyTests(TariffFixtures, TransactionTestCase):
    def setUp(self): self.people()

    def together(self, first, second):
        barrier = Barrier(2)
        def run(fn):
            close_old_connections()
            try:
                barrier.wait(timeout=10); return fn().status_code
            finally: connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool: return sorted(pool.map(run,(first,second)))

    def test_same_request_race_creates_single_tariff_and_audit(self):
        request = str(uuid4())
        self.assertEqual(self.together(lambda:self.configure(request_id=request),lambda:self.configure(request_id=request)),[200,201])
        self.assertEqual((MonthlyTariff.objects.count(),TariffChange.objects.count()),(1,1))

    def test_two_admins_cannot_overwrite_initial_configuration_or_revision(self):
        second = User.objects.create(username='administracion.segunda',role=UserRole.SUPER_ADMIN,password='!')
        self.tokens[second.pk] = issue_access_token(AuthSession.objects.create(user=second,expires_at=timezone.now()+timezone.timedelta(minutes=10)))
        self.assertEqual(self.together(lambda:self.configure(),lambda:self.configure(second,amount=45000)),[201,409])
        self.assertEqual((MonthlyTariff.objects.count(),TariffChange.objects.count()),(1,1))
        self.assertEqual(self.together(lambda:self.configure(revision=1,amount=50000),lambda:self.configure(second,revision=1,amount=60000)),[201,409])
        self.assertEqual(TariffChange.objects.count(),2)

    def test_same_request_different_targets_cannot_create_two_changes(self):
        request = str(uuid4())
        self.assertEqual(self.together(lambda:self.configure(request_id=request),lambda:self.configure(target_id=self.b.pk,request_id=request)),[201,409])
        self.assertEqual((MonthlyTariff.objects.count(),TariffChange.objects.count()),(1,1))
