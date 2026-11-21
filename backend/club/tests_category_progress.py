from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import CategoryChangeCommand, Enrollment, StudentChange, StudentGroupPeriod
from .student_categories import record_initial_category
from .tests_evaluations import EvaluationFixtures


class CategoryProgressFixtures(EvaluationFixtures):
    def prepare_category(self):
        self.prepare()
        self.student.category='INTERMEDIO'; self.student.save(update_fields=['category'])
        record_initial_category(self.root,self.student)

    def change(self, person=None, student=None, **extra):
        return self.client_for(person or self.teacher).post(f'/api/alumnas/{(student or self.student).pk}/categoria/',
            {'request_id':str(uuid4()),'revision':0,'category':'PREPARACION','reason':'Dominio técnico observado en entrenamiento',**extra},format='json')

    def history(self, person=None, student=None, **query):
        return self.client_for(person or self.teacher).get(f'/api/alumnas/{(student or self.student).pk}/categoria/',query)


class CategoryProgressTests(CategoryProgressFixtures,TestCase):
    def setUp(self):self.prepare_category()

    def test_teacher_changes_category_with_reason_server_actor_and_no_group_or_grade_change(self):
        self.create(); before=timezone.now()
        periods=list(StudentGroupPeriod.objects.values()); enrollment=list(Enrollment.objects.values())
        response=self.change(); self.assertEqual(response.status_code,200)
        self.student.refresh_from_db()
        self.assertEqual((self.student.category,self.student.revision,self.student.current_group_id),('PREPARACION',1,self.a.pk))
        self.assertEqual(list(StudentGroupPeriod.objects.values()),periods); self.assertEqual(list(Enrollment.objects.values()),enrollment)
        self.assertEqual(str(self.student.evaluations.get().grade),'5.5')
        event=StudentChange.objects.filter(actor=self.teacher).get()
        self.assertGreaterEqual(event.created_at,before)
        self.assertEqual(event.changes['category']['before']['code'],'INTERMEDIO')
        self.assertEqual(event.changes['category']['after']['code'],'PREPARACION')
        self.assertEqual(CategoryChangeCommand.objects.get().change,event)

    def test_admin_guardian_and_unassigned_teacher_cannot_change(self):
        for person in (self.root,self.guardian,self.other):self.assertEqual(self.change(person).status_code,403)
        self.assertEqual(self.change(student=self.second).status_code,403)
        self.assertFalse(CategoryChangeCommand.objects.exists())

    def test_current_replacement_can_make_explicit_category_decision(self):
        self.assertEqual(self.change(self.replacement).status_code,200)
        self.assertEqual(self.history().data['results'][0]['actor_name'],'Fernanda Lagos Morales')

    def test_missing_invalid_same_category_and_forged_server_fields_rejected(self):
        for extra in ({'category':'AVANZADO'},{'reason':' '},{'group_id':self.b.pk},{'actor':self.root.pk},{'created_at':timezone.now().isoformat()}):
            self.assertEqual(self.change(**extra).status_code,400)
        self.assertEqual(self.change(category='INTERMEDIO').status_code,409)
        self.assertFalse(CategoryChangeCommand.objects.exists())

    def test_stale_revision_requires_reload(self):
        self.student.revision=1;self.student.save(update_fields=['revision'])
        self.assertEqual(self.change().status_code,409)
        self.assertFalse(CategoryChangeCommand.objects.exists())

    def test_initial_category_is_still_admin_registration_not_teacher_overwrite(self):
        self.student.category=None;self.student.save(update_fields=['category'])
        self.assertFalse(self.history().data['can_change'])
        self.assertEqual(self.change().status_code,409)
        self.assertFalse(CategoryChangeCommand.objects.exists())

    def test_suspended_or_finalized_enrollment_prevents_new_decision(self):
        Enrollment.objects.filter(student=self.student).update(status='suspendida')
        self.assertFalse(self.history().data['can_change']); self.assertEqual(self.change().status_code,409)
        Enrollment.objects.filter(student=self.student).update(status='finalizada',ends_at=timezone.now())
        self.assertEqual(self.change().status_code,403)
        self.assertEqual(self.history(self.root).status_code,200)
        self.assertFalse(CategoryChangeCommand.objects.exists())

    def test_retries_do_not_duplicate_or_restore_old_category(self):
        request=str(uuid4()); self.assertEqual(self.change(request_id=request).status_code,200)
        self.assertEqual(self.change(request_id=request).status_code,200)
        self.assertEqual(self.change(request_id=request,reason='Otro motivo').status_code,409)
        self.assertEqual(self.change(revision=1,category='FEDERADA').status_code,200)
        response=self.change(request_id=request)
        self.assertEqual(response.status_code,200);self.assertEqual(response.data['student']['category'],'FEDERADA')
        self.assertEqual(CategoryChangeCommand.objects.count(),2)

    def test_retry_uuid_cannot_be_reused_for_another_authorized_student(self):
        self.second.current_group=self.a;self.second.category='INICIO';self.second.save(update_fields=['current_group','category'])
        request=str(uuid4());self.change(request_id=request)
        self.assertEqual(self.change(student=self.second,request_id=request).status_code,409)
        self.second.refresh_from_db();self.assertEqual(self.second.category,'INICIO')

    def test_history_projects_only_category_without_private_profile_and_labels_admin(self):
        event=StudentChange.objects.get()
        event.changes['profile']={'secret':'private-contact-value'};event.changes['display_name']={'before':'private-old-name','after':self.student.display_name}
        event.save(update_fields=['changes']);self.change()
        response=self.history(self.guardian)
        self.assertEqual(response.status_code,200);self.assertFalse(response.data['can_change'])
        self.assertIsNone(response.data['results'][0]['reason'])
        self.assertEqual(response.data['results'][1]['actor_name'],'Administración')
        for forbidden in ('private-contact-value','private-old-name','administracion','actor_username','profile'):
            self.assertNotIn(forbidden,str(response.data))
        self.assertTrue(self.history().data['results'][0]['reason'])
        self.assertEqual(response['Cache-Control'],'no-store')
        self.assertEqual(self.history(self.root).data['count'],2)

    def test_revocation_ends_live_consultation_and_writes_even_on_retry(self):
        request=str(uuid4());self.change(request_id=request)
        self.link.can_view=False;self.link.save(update_fields=['can_view'])
        self.assertEqual(self.history(self.guardian).status_code,403)
        self.assignment.revoked_at=timezone.now();self.assignment.save(update_fields=['revoked_at'])
        self.assertEqual(self.history().status_code,403);self.assertEqual(self.change(request_id=request).status_code,403)
        self.temporary.ends_at=timezone.now()-timedelta(seconds=1);self.temporary.save(update_fields=['ends_at'])
        self.assertEqual(self.change(self.replacement).status_code,403)

    def test_alien_ids_and_unauthenticated_requests_do_not_expose_history(self):
        self.assertEqual(self.history(self.other).status_code,403)
        self.assertEqual(self.history(student=self.second).status_code,403)
        self.assertEqual(APIClient().get(f'/api/alumnas/{self.student.pk}/categoria/').status_code,401)
        self.assertEqual(self.history(page=2).status_code,404)

    def test_receipt_failure_rolls_back_student_and_audit(self):
        with patch('club.category_progress.CategoryChangeCommand.objects.create',side_effect=RuntimeError('synthetic receipt failure')):
            with self.assertRaises(RuntimeError):self.change()
        self.student.refresh_from_db();self.assertEqual((self.student.category,self.student.revision),('INTERMEDIO',0))
        self.assertEqual(StudentChange.objects.count(),1)

    def test_historical_reentry_label_does_not_expose_other_audit_fields(self):
        StudentChange.objects.create(student=self.student,actor=self.root,changes={
            'category':{'before':{'code':'INICIO','name':'Inicio'},'after':{'code':'INTERMEDIO','name':'Intermedio'}},
            'confirmation':{'after':'private-confirmation-detail'},'profile':{'secret':'private-profile'},
        })
        data=self.history(self.guardian).data['results'][0]
        self.assertEqual(data['source'],'reentry');self.assertEqual(data['actor_name'],'Administración')
        self.assertNotIn('private',str(data))


class CategoryProgressConcurrencyTests(CategoryProgressFixtures,TransactionTestCase):
    def setUp(self):self.prepare_category()

    def together(self,first,second):
        barrier=Barrier(2)
        def run(fn):
            close_old_connections()
            try:barrier.wait(timeout=10);return fn().status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:return list(pool.map(run,(first,second)))

    def test_two_teachers_cannot_overwrite_same_student_revision(self):
        self.assertEqual(sorted(self.together(lambda:self.change(),lambda:self.change(self.replacement,category='FEDERADA'))),[200,409])
        self.assertEqual(CategoryChangeCommand.objects.count(),1);self.assertEqual(StudentChange.objects.count(),2)

    def test_concurrent_retries_create_only_one_change(self):
        request=str(uuid4())
        self.assertEqual(self.together(lambda:self.change(request_id=request),lambda:self.change(request_id=request)),[200,200])
        self.assertEqual(CategoryChangeCommand.objects.count(),1);self.assertEqual(StudentChange.objects.count(),2)
