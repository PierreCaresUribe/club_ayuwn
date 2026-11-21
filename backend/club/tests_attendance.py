from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
from django.db import close_old_connections,connections
from django.test import TestCase,TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import User,UserRole
from .models import (AttendanceChange,AttendanceRecord,AttendanceSubmission,Enrollment,EnrollmentChange,
                     Notice,StudentGroupPeriod,TeachingAssignment,TrainingSession,TrainingSessionCommand)
from .tests_training_sessions import SessionFixtures


class AttendanceFixtures(SessionFixtures):
    def client_for(self,person):
        client=APIClient();client.force_authenticate(user=person);return client

    def prepare_attendance(self):
        self.prepare_sessions();base=timezone.now()-timedelta(hours=2)
        Enrollment.objects.all().update(starts_at=base)
        EnrollmentChange.objects.all().update(effective_at=base)
        StudentGroupPeriod.objects.all().update(starts_at=base)
        self.second.current_group=self.a;self.second.save(update_fields=['current_group'])
        StudentGroupPeriod.objects.filter(student=self.second).update(group=self.a)
        self.start=timezone.now()-timedelta(minutes=30);self.session=self.session_fixture()
        self.path=f'/api/entrenamientos/{self.session.pk}/asistencia/'
        self.replacement=User.objects.create(username='paula.vergara',first_name='Paula',last_name='Vergara Ríos',role=UserRole.TEACHER,password='!')
        self.substitution=TeachingAssignment.objects.create(teacher=self.replacement,group=self.a,
            starts_at=timezone.now()-timedelta(minutes=1),ends_at=timezone.now()+timedelta(hours=1),is_substitution=True)

    def roster(self,person=None):return self.client_for(person or self.teacher).get(self.path)

    def payload(self,**extra):
        roster=self.roster().data
        return {'request_id':str(uuid4()),'revision':roster['session']['revision'],'roster_token':roster['roster_token'],
            'records':[{'student_id':item['student_id'],'status':'absent'} for item in roster['records']],**extra}

    def confirm(self,data=None,person=None):
        return self.client_for(person or self.teacher).post(self.path,data or self.payload(),format='json')

    def correction(self,record,person=None,**extra):
        return self.client_for(person or self.teacher).post(f'/api/asistencias/{record.pk}/corregir/',
            {'request_id':str(uuid4()),'revision':record.revision,'status':'present','reason':'Se corrigió un error de registro',**extra},format='json')


class AttendanceTests(AttendanceFixtures,TestCase):
    def setUp(self):self.prepare_attendance()

    def test_pending_is_not_absence_and_only_linked_students_are_visible_to_guardian(self):
        root=self.roster(self.root);teacher=self.roster();guardian=self.roster(self.guardian)
        self.assertEqual(len(root.data['records']),2);self.assertEqual(len(teacher.data['records']),2)
        self.assertTrue(teacher.data['can_confirm']);self.assertFalse(root.data['can_confirm'])
        self.assertEqual([item['student_id'] for item in guardian.data['records']],[self.student.pk])
        self.assertTrue(all(item['status'] is None for item in teacher.data['records']))
        self.assertFalse(AttendanceRecord.objects.exists());self.assertEqual(teacher['Cache-Control'],'no-store')

    def test_confirmation_requires_exact_complete_valid_list(self):
        data=self.payload()
        for records in (data['records'][:1],data['records']+[{'student_id':999999,'status':'present'}]):
            self.assertEqual(self.confirm({**data,'records':records}).status_code,409)
        self.assertEqual(self.confirm({**data,'records':data['records']*2}).status_code,400)
        self.assertEqual(self.confirm({**data,'records':[{'student_id':self.student.pk,'status':'pending'}]}).status_code,400)
        self.assertFalse(AttendanceSubmission.objects.exists());self.assertFalse(AttendanceRecord.objects.exists())

    def test_confirm_records_author_server_time_proof_and_blocks_cancellation(self):
        now=timezone.now();result=self.confirm();self.assertEqual(result.status_code,200)
        self.session.refresh_from_db();self.assertIsNotNone(self.session.attendance_confirmed_at)
        self.assertEqual(AttendanceRecord.objects.count(),2);self.assertEqual(AttendanceChange.objects.count(),2)
        for row in AttendanceRecord.objects.all():
            self.assertEqual(row.submission.author,self.teacher);self.assertGreaterEqual(row.updated_at,now)
            self.assertEqual(row.group_period.group_id,self.session.group_id)
        self.assertEqual(self.cancel(self.session).status_code,409);self.assertFalse(Notice.objects.exists())

    def test_confirmation_retry_is_idempotent_and_mutated_request_is_denied(self):
        data=self.payload();self.assertEqual(self.confirm(data).status_code,200)
        self.assertEqual(self.confirm(data).status_code,200)
        changed=[{**item,'status':'present'} for item in data['records']]
        self.assertEqual(self.confirm({**data,'records':changed}).status_code,409)
        self.assertEqual(AttendanceChange.objects.count(),2)

    def test_root_guardian_and_unassigned_teacher_cannot_confirm(self):
        data=self.payload()
        for person in (self.root,self.guardian,self.other):self.assertEqual(self.confirm(data,person).status_code,403)
        self.assignment.revoked_at=timezone.now();self.assignment.save(update_fields=['revoked_at'])
        self.assertEqual(self.confirm(data).status_code,403)

    def test_ordinary_window_has_inclusive_deadline_and_rejects_future_and_late(self):
        data=self.payload();deadline=self.session.ends_at+timedelta(hours=2)
        for at in (self.session.starts_at-timedelta(microseconds=1),deadline+timedelta(microseconds=1)):
            with patch('club.attendance.timezone.now',return_value=at):self.assertEqual(self.confirm(data).status_code,409)
        with patch('club.attendance.timezone.now',return_value=deadline):self.assertEqual(self.confirm(data).status_code,200)

    def test_cancelled_class_never_creates_absence(self):
        data=self.payload();self.assertEqual(self.cancel(self.session).status_code,200)
        response=self.roster();self.assertEqual(response.data['records'],[]);self.assertFalse(response.data['can_confirm'])
        self.assertEqual(self.confirm(data).status_code,409);self.assertFalse(AttendanceRecord.objects.exists())

    def test_rc01_later_transfer_and_withdrawal_preserve_eligibility(self):
        data=self.payload()
        self.assertEqual(self.client_for(self.root).patch(f'/api/alumnas/{self.student.pk}/',
            {'revision':0,'group_id':self.b.pk,'group_change_reason':'Traslado después del inicio'},format='json').status_code,200)
        self.assertEqual(self.withdraw(self.command(revision=1)).status_code,200)
        self.assertEqual(self.confirm(data).status_code,200)
        self.assertTrue(AttendanceRecord.objects.filter(student=self.student).exists())

    def test_stale_preclass_roster_requires_reload_instead_of_inventing_absence(self):
        self.session.starts_at=timezone.now()+timedelta(minutes=10);self.session.ends_at=self.session.starts_at+timedelta(hours=1)
        self.session.save(update_fields=['starts_at','ends_at']);data=self.payload()
        self.client_for(self.root).patch(f'/api/alumnas/{self.student.pk}/',
            {'revision':0,'group_id':self.b.pk,'group_change_reason':'Traslado antes del inicio'},format='json')
        with patch('club.attendance.timezone.now',return_value=self.session.starts_at+timedelta(minutes=1)):
            self.assertEqual(self.confirm(data).status_code,409)
        self.assertFalse(AttendanceSubmission.objects.exists())

    def test_replacement_can_correct_other_author_with_complete_trace(self):
        self.confirm();record=AttendanceRecord.objects.get(student=self.student)
        self.assertEqual(self.correction(record,self.replacement).status_code,200)
        record.refresh_from_db();self.assertEqual(record.status,'present');self.assertFalse(record.justification_applicable)
        self.assertEqual(record.submission.author,self.teacher);self.assertEqual(record.updated_by,self.replacement)
        change=record.changes.get(action='corrected');self.assertEqual(change.before_status,'absent')
        self.assertEqual(change.after_status,'present');self.assertEqual(change.actor,self.replacement)
        self.assertTrue(change.reason);self.assertLessEqual(change.effective_at,change.created_at)

    def test_correction_requires_reason_and_revision_without_overwriting_another_teacher(self):
        self.confirm();record=AttendanceRecord.objects.get(student=self.student)
        self.assertEqual(self.correction(record,reason=' ').status_code,400)
        self.assertEqual(self.correction(record,self.replacement).status_code,200)
        self.assertEqual(self.correction(record).status_code,409)
        self.assertEqual(record.changes.filter(action='corrected').count(),1)

    def test_root_guardian_and_expired_substitute_cannot_correct(self):
        self.confirm();record=AttendanceRecord.objects.get(student=self.student)
        for person in (self.root,self.guardian):self.assertEqual(self.correction(record,person).status_code,403)
        self.substitution.ends_at=timezone.now()-timedelta(seconds=1);self.substitution.save(update_fields=['ends_at'])
        self.assertEqual(self.correction(record,self.replacement).status_code,403)
        self.assignment.revoked_at=timezone.now();self.assignment.save(update_fields=['revoked_at'])
        self.assertEqual(self.correction(record).status_code,403)

    def test_correction_after_ordinary_deadline_is_audited_and_retry_does_not_restore_old_status(self):
        self.confirm();record=AttendanceRecord.objects.get(student=self.student);request=str(uuid4())
        at=self.session.ends_at+timedelta(hours=3)
        with patch('club.attendance.timezone.now',return_value=at):
            self.assertEqual(self.correction(record,request_id=request).status_code,200)
            self.assertEqual(self.correction(record,request_id=request).status_code,200)
        self.assertEqual(record.changes.filter(action='corrected').count(),1)

    def test_absent_present_absent_updates_applicability_without_erasing_history(self):
        self.confirm();record=AttendanceRecord.objects.get(student=self.student)
        self.correction(record);record.refresh_from_db();self.assertFalse(record.justification_applicable)
        self.assertEqual(self.correction(record,status='absent').status_code,200)
        record.refresh_from_db();self.assertTrue(record.justification_applicable);self.assertEqual(record.changes.count(),3)

    def test_guardian_history_is_own_only_and_internal_reason_is_not_exposed(self):
        self.confirm();record=AttendanceRecord.objects.get(student=self.student);other=AttendanceRecord.objects.get(student=self.second)
        self.correction(record,self.replacement)
        path=f'/api/asistencias/{record.pk}/historial/'
        root=self.client_for(self.root).get(path);guardian=self.client_for(self.guardian).get(path)
        self.assertTrue(root.data['results'][0]['reason']);self.assertIsNone(guardian.data['results'][0]['reason'])
        self.assertEqual(guardian.data['results'][0]['actor_name'],'Paula Vergara Ríos')
        self.assertEqual(self.client_for(self.guardian).get(f'/api/asistencias/{other.pk}/historial/').status_code,403)
        self.assertEqual(self.correction(other,self.guardian).status_code,403)

    def test_audit_failures_roll_back_confirmation_and_correction(self):
        data=self.payload()
        with patch('club.attendance.AttendanceChange.objects.bulk_create',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.confirm(data)
        self.assertFalse(AttendanceSubmission.objects.exists());self.assertFalse(AttendanceRecord.objects.exists())
        self.session.refresh_from_db();self.assertIsNone(self.session.attendance_confirmed_at)
        self.confirm(data);record=AttendanceRecord.objects.get(student=self.student)
        with patch('club.attendance.AttendanceChange.objects.create',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.correction(record)
        record.refresh_from_db();self.assertEqual(record.status,'absent');self.assertEqual(record.revision,0)

    def test_server_fields_unknown_status_and_cross_command_uuid_are_rejected(self):
        data=self.payload()
        self.assertEqual(self.confirm({**data,'author':self.root.pk}).status_code,400)
        self.assertEqual(self.confirm(data).status_code,200)
        record=AttendanceRecord.objects.get(student=self.student)
        self.assertEqual(self.correction(record,request_id=data['request_id']).status_code,409)
        self.assertEqual(self.correction(record,status='excused').status_code,400)


class AttendanceConcurrencyTests(AttendanceFixtures,TransactionTestCase):
    def setUp(self):self.prepare_attendance()

    def together(self,first,second):
        barrier=Barrier(2)
        def run(fn):
            close_old_connections()
            try:barrier.wait(timeout=10);return fn().status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:return list(pool.map(run,(first,second)))

    def test_two_confirmations_do_not_duplicate_marks(self):
        first=self.payload();second={**first,'request_id':str(uuid4())}
        self.assertEqual(sorted(self.together(lambda:self.confirm(first),lambda:self.confirm(second,self.replacement))),[200,409])
        self.assertEqual(AttendanceRecord.objects.count(),2);self.assertEqual(AttendanceChange.objects.count(),2)

    def test_two_teachers_correcting_same_revision_do_not_silently_overwrite(self):
        self.confirm();record=AttendanceRecord.objects.get(student=self.student)
        self.assertEqual(sorted(self.together(lambda:self.correction(record),lambda:self.correction(record,self.replacement))),[200,409])
        self.assertEqual(record.changes.filter(action='corrected').count(),1)

    def test_confirmation_and_cancellation_have_one_consistent_winner(self):
        data=self.payload()
        results=self.together(lambda:self.confirm(data),lambda:self.cancel(self.session))
        self.assertEqual(sorted(results),[200,409]);self.session.refresh_from_db()
        if self.session.status=='cancelled':self.assertFalse(AttendanceRecord.objects.exists());self.assertEqual(Notice.objects.count(),1)
        else:self.assertEqual(AttendanceRecord.objects.count(),2);self.assertFalse(Notice.objects.exists())
