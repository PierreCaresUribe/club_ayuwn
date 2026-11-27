from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import User, UserRole
from .models import Enrollment, Evaluation, EvaluationChange, EvaluationCommand, TeachingAssignment, StudentGroupPeriod
from .tests_notices import NoticeFixtures


class EvaluationFixtures(NoticeFixtures):
    def prepare(self):
        self.people()
        self.replacement = User.objects.create(username='fernanda.lagos', first_name='Fernanda',
            last_name='Lagos Morales', role=UserRole.TEACHER, password='!')
        self.temporary = TeachingAssignment.objects.create(teacher=self.replacement, group=self.a,
            starts_at=timezone.now()-timedelta(minutes=1), ends_at=timezone.now()+timedelta(hours=1), is_substitution=True)

    def client_for(self, person):
        client = APIClient(); client.force_authenticate(user=person); return client

    def evaluation_payload(self, **extra):
        return {'request_id':str(uuid4()), 'student_revision':0,
            'evaluation_date':timezone.localdate().isoformat(), 'criterion':'Equilibrio en desplazamiento', 'grade':'5.5', **extra}

    def create(self, data=None, person=None, student=None):
        return self.client_for(person or self.teacher).post(f'/api/alumnas/{(student or self.student).pk}/evaluaciones/',
            self.evaluation_payload() if data is None else data, format='json')

    def correct(self, row, person=None, **extra):
        return self.client_for(person or self.teacher).post(f'/api/evaluaciones/{row.pk}/corregir/',
            {'request_id':str(uuid4()), 'revision':row.revision, 'grade':'6.0', 'reason':'Corrección de digitación', **extra}, format='json')


class EvaluationTests(EvaluationFixtures, TestCase):
    def setUp(self): self.prepare()

    def test_creation_preserves_category_group_and_records_server_author_audit(self):
        before=timezone.now(); category=self.student.category
        response=self.create(); self.assertEqual(response.status_code,201)
        row=Evaluation.objects.get(); self.student.refresh_from_db()
        self.assertEqual(row.author,self.teacher); self.assertEqual(row.group,self.a)
        self.assertEqual((self.student.category,self.student.current_group),(category,self.a))
        self.assertGreaterEqual(row.created_at,before)
        self.assertEqual(row.changes.get().after_grade,Decimal('5.5'))
        self.assertEqual(response.data['author_name'],'Natalia Ferrada Rivas')
        self.assertEqual(response['Cache-Control'],'no-store')

    def test_grade_boundaries_precision_empty_criterion_and_future_date(self):
        for grade in ('0.9','7.1','5.55','NaN','Infinity',None,True):
            self.assertEqual(self.create(self.evaluation_payload(grade=grade)).status_code,400)
        self.assertEqual(self.create(self.evaluation_payload(criterion='  ')).status_code,400)
        self.assertEqual(self.create(self.evaluation_payload(evaluation_date=(timezone.localdate()+timedelta(days=2)).isoformat())).status_code,400)
        for grade in ('1.0','7.0'):
            self.assertEqual(self.create(self.evaluation_payload(grade=grade)).status_code,201)

    def test_admin_guardian_and_outside_group_cannot_create_even_with_forged_actor(self):
        for person in (self.root,self.guardian,self.other):
            self.assertEqual(self.create(person=person).status_code,403)
        self.assertEqual(self.create(student=self.second).status_code,403)
        for extra in ({'author':self.root.pk},{'created_at':timezone.now().isoformat()}, {'category':'FEDERADA'}, {'group_id':self.b.pk}):
            self.assertEqual(self.create(self.evaluation_payload(**extra)).status_code,400)
        self.assertFalse(Evaluation.objects.exists())

    def test_create_retry_is_idempotent_and_request_mutation_or_reuse_conflicts(self):
        data=self.evaluation_payload(); first=self.create(data)
        self.assertEqual(self.create(data).data['id'],first.data['id'])
        self.assertEqual(self.create({**data,'grade':'6.0'}).status_code,409)
        row=Evaluation.objects.get()
        self.assertEqual(self.correct(row,request_id=data['request_id']).status_code,409)
        self.assertEqual((Evaluation.objects.count(),EvaluationChange.objects.count(),EvaluationCommand.objects.count()),(1,1,1))

    def test_revision_and_disabled_enrollment_prevent_stale_registration(self):
        self.student.revision=1; self.student.save(update_fields=['revision'])
        self.assertEqual(self.create().status_code,409)
        Enrollment.objects.filter(student=self.student).update(status='suspendida')
        self.assertEqual(self.create(self.evaluation_payload(student_revision=1)).status_code,409)
        self.assertFalse(Evaluation.objects.exists())

    def test_readonly_guardian_scope_revalidated_on_list_detail_and_history(self):
        self.create(); row=Evaluation.objects.get()
        paths=[f'/api/alumnas/{self.student.pk}/evaluaciones/',f'/api/evaluaciones/{row.pk}/',f'/api/evaluaciones/{row.pk}/historial/']
        for person in (self.guardian,self.root):
            for path in paths:
                response=self.client_for(person).get(path); self.assertEqual(response.status_code,200)
                self.assertEqual(response['Cache-Control'],'no-store')
            detail=self.client_for(person).get(paths[1]); self.assertFalse(detail.data['can_correct'])
            self.assertFalse(self.client_for(person).get(paths[0]).data['can_create'])
        for path in paths:
            self.assertEqual(self.client_for(self.other).get(path).status_code,403)
            self.assertEqual(APIClient().get(path).status_code,401)
        self.link.can_view=False; self.link.save(update_fields=['can_view'])
        for path in paths:self.assertEqual(self.client_for(self.guardian).get(path).status_code,403)

    def test_own_correction_requires_reason_preserves_original_and_history(self):
        self.create(); row=Evaluation.objects.get(); initial=row.created_at
        self.assertEqual(self.correct(row,reason='  ').status_code,400)
        self.assertEqual(self.correct(row,grade='5.5').status_code,409)
        self.assertEqual(self.correct(row).status_code,200)
        row.refresh_from_db(); self.assertEqual(row.grade,Decimal('6.0'))
        self.assertEqual((row.author,row.created_at,row.revision),(self.teacher,initial,1))
        event=row.changes.get(action='corrected')
        self.assertEqual((event.before_grade,event.after_grade,event.actor),(Decimal('5.5'),Decimal('6.0'),self.teacher))
        history=f'/api/evaluaciones/{row.pk}/historial/'
        self.assertEqual(self.client_for(self.teacher).get(history).data['results'][0]['reason'],'Corrección de digitación')
        self.assertIsNone(self.client_for(self.guardian).get(history).data['results'][0]['reason'])
        self.assertEqual(row.changes.count(),2)

    def test_replacement_admin_and_guardian_cannot_correct_someone_elses_grade(self):
        self.create(); row=Evaluation.objects.get()
        self.assertEqual(self.client_for(self.replacement).get(f'/api/evaluaciones/{row.pk}/').status_code,200)
        for person in (self.replacement,self.root,self.guardian):
            self.assertEqual(self.correct(row,person).status_code,403)
        self.assertEqual(row.changes.count(),1)

    def test_expired_revoked_assignment_and_changed_role_block_writes_and_reads(self):
        data=self.evaluation_payload(); self.create(data); row=Evaluation.objects.get()
        self.assignment.ends_at=timezone.now()-timedelta(seconds=1); self.assignment.save(update_fields=['ends_at'])
        self.assertEqual(self.create(data).status_code,403)
        self.assertEqual(self.correct(row).status_code,403)
        self.assertEqual(self.client_for(self.teacher).get(f'/api/evaluaciones/{row.pk}/').status_code,403)
        self.temporary.revoked_at=timezone.now(); self.temporary.save(update_fields=['revoked_at'])
        self.assertEqual(self.create(person=self.replacement).status_code,403)
        self.teacher.role=UserRole.SUPER_ADMIN; self.teacher.save(update_fields=['role'])
        self.assertEqual(self.correct(row).status_code,403)

    def test_correction_retry_does_not_restore_old_grade_and_stale_revision_conflicts(self):
        self.create(); row=Evaluation.objects.get(); request=str(uuid4())
        self.assertEqual(self.correct(row,request_id=request).status_code,200)
        self.assertEqual(self.correct(row).status_code,409)
        self.assertEqual(self.correct(row,request_id=request).status_code,200)
        self.assertEqual(self.correct(row,request_id=request,grade='6.5').status_code,409)
        row.refresh_from_db(); self.assertEqual(self.correct(row,grade='6.5').status_code,200)
        response=self.correct(row,request_id=request,revision=0)
        self.assertEqual(response.status_code,200); self.assertEqual(response.data['grade'],'6.5')
        self.assertEqual(row.changes.count(),3)

    def test_audit_failure_rolls_back_whole_creation_and_correction(self):
        with patch('club.evaluations.EvaluationChange.objects.create',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.create()
        self.assertFalse(Evaluation.objects.exists()); self.assertFalse(EvaluationCommand.objects.exists())
        self.create(); row=Evaluation.objects.get()
        with patch('club.evaluations.EvaluationChange.objects.create',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.correct(row)
        row.refresh_from_db(); self.assertEqual((row.grade,row.revision),(Decimal('5.5'),0))

    def test_sql_range_and_protected_history_prevent_invalid_grade_and_delete(self):
        self.create(); row=Evaluation.objects.get()
        with self.assertRaises(IntegrityError),transaction.atomic():
            Evaluation.objects.filter(pk=row.pk).update(grade=Decimal('7.1'))
        self.assertEqual(self.client_for(self.teacher).delete(f'/api/evaluaciones/{row.pk}/').status_code,405)
        self.assertEqual(row.changes.count(),1)

    def test_club_date_uses_server_santiago_day_not_utc_or_device_day(self):
        from datetime import datetime, timezone as tz
        clock=datetime(2026,11,22,1,0,tzinfo=tz.utc)
        # Keep authorization fixtures valid at the simulated server instant,
        # regardless of the actual day on which this regression is executed.
        self.assignment.starts_at=clock-timedelta(days=1)
        self.assignment.save(update_fields=['starts_at'])
        Enrollment.objects.filter(student=self.student).update(starts_at=clock-timedelta(days=1))
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=clock-timedelta(days=1))
        with patch('club.evaluation_views.timezone.now',return_value=clock):
            response=self.client_for(self.teacher).get(f'/api/alumnas/{self.student.pk}/evaluaciones/')
            self.assertEqual(response.data['today'],'2026-11-21')
            self.assertEqual(self.create(self.evaluation_payload(evaluation_date='2026-11-22')).status_code,400)

    def test_pagination_and_student_or_group_transfer_do_not_leak_history(self):
        self.create(); row=Evaluation.objects.get()
        self.assertEqual(self.client_for(self.teacher).get(f'/api/alumnas/{self.student.pk}/evaluaciones/?page=2').status_code,404)
        self.student.current_group=self.b; self.student.save(update_fields=['current_group'])
        self.assertEqual(self.correct(row).status_code,403)
        self.assertEqual(self.client_for(self.teacher).get(f'/api/evaluaciones/{row.pk}/historial/').status_code,403)
        self.assertEqual(self.client_for(self.guardian).get(f'/api/evaluaciones/{row.pk}/historial/').status_code,200)


class EvaluationConcurrencyTests(EvaluationFixtures, TransactionTestCase):
    def setUp(self):self.prepare()

    def together(self, first, second):
        barrier=Barrier(2)
        def run(fn):
            close_old_connections()
            try:barrier.wait(timeout=10); return fn().status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:return list(pool.map(run,(first,second)))

    def test_two_retries_create_only_one_evaluation(self):
        data=self.evaluation_payload()
        self.assertEqual(sorted(self.together(lambda:self.create(data),lambda:self.create(data))),[200,201])
        self.assertEqual((Evaluation.objects.count(),EvaluationChange.objects.count()),(1,1))

    def test_two_corrections_of_same_revision_do_not_overwrite_silently(self):
        self.create(); row=Evaluation.objects.get()
        self.assertEqual(sorted(self.together(lambda:self.correct(row),lambda:self.correct(row,grade='6.5'))),[200,409])
        self.assertEqual(row.changes.count(),2)
