from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .models import (CancellationRecipient, Enrollment, EnrollmentChange, Guardianship, Notice,
                     StudentGroupPeriod, TrainingSession, TrainingSessionChange, TrainingSessionCommand)
from .tests_student_categories import CategoryFixtures
from .tests_student_withdrawal import WithdrawalFixtures
from .training_sessions import eligible_periods, lock_for_attendance
from .training_sessions import SessionConflict
from rest_framework.exceptions import PermissionDenied


class SessionFixtures(WithdrawalFixtures):
    def prepare_sessions(self):
        self.people()
        for enrollment in Enrollment.objects.all():
            EnrollmentChange.objects.create(enrollment=enrollment, actor=self.root, origin='registration',
                before_status=None, after_status='habilitada', effective_at=enrollment.starts_at, reason='Datos ficticios')
        self.start = timezone.now() + timedelta(hours=1)

    def payload_session(self, **extra):
        return {'request_id':str(uuid4()), 'group_id':self.a.pk, 'starts_at':self.start.isoformat(),
            'ends_at':(self.start+timedelta(hours=1)).isoformat(), **extra}

    def create_session(self, person=None, data=None):
        return self.client_for(person or self.root).post('/api/entrenamientos/', data or self.payload_session(), format='json')

    def session_fixture(self, **extra):
        return TrainingSession.objects.create(group=self.a, starts_at=self.start,
            ends_at=self.start+timedelta(hours=1), created_by=self.root, **extra)

    def cancel(self, row, person=None, **extra):
        return self.client_for(person or self.root).post(f'/api/entrenamientos/{row.pk}/cancelar/',
            {'request_id':str(uuid4()), 'revision':row.revision, 'reason':'Cambio de disponibilidad del recinto', **extra}, format='json')


class TrainingSessionTests(SessionFixtures, TestCase):
    def setUp(self): self.prepare_sessions()

    def test_root_and_current_teacher_create_with_server_actor_audit_and_public_name(self):
        now = timezone.now()
        root = self.create_session()
        self.assertEqual(root.status_code, 201)
        self.assertEqual(root.data['created_by_name'], 'Administración')
        second = self.create_session(self.teacher, self.payload_session(starts_at=(self.start+timedelta(hours=3)).isoformat(),
            ends_at=(self.start+timedelta(hours=4)).isoformat()))
        self.assertEqual(second.status_code,201)
        row = TrainingSession.objects.get(pk=second.data['id'])
        self.assertEqual(row.created_by, self.teacher)
        self.assertGreaterEqual(row.created_at, now)
        self.assertEqual(TrainingSessionChange.objects.filter(session=row).get().actor, self.teacher)
        self.assertNotIn('admin_demo', str(root.data))

    def test_guardian_other_group_teacher_and_revoked_assignment_cannot_create(self):
        self.assertEqual(self.create_session(self.guardian).status_code,403)
        self.assertEqual(self.create_session(self.teacher,self.payload_session(group_id=self.b.pk)).status_code,403)
        self.assignment.revoked_at=timezone.now(); self.assignment.save(update_fields=['revoked_at'])
        self.assertEqual(self.create_session(self.teacher).status_code,403)
        self.assertFalse(TrainingSession.objects.exists())

    def test_invalid_period_and_forged_server_fields_are_rejected(self):
        for extra in ({'ends_at':self.start.isoformat()}, {'created_by':self.teacher.pk},
                      {'status':'cancelled'}, {'attendance_confirmed_at':self.start.isoformat()}, {'is_urgent':True}):
            self.assertEqual(self.create_session(data=self.payload_session(**extra)).status_code,400)
        self.assertFalse(TrainingSession.objects.exists())

    def test_create_retry_does_not_duplicate_and_changed_content_conflicts(self):
        data=self.payload_session()
        first=self.create_session(data=data)
        self.assertEqual(self.create_session(data=data).data['id'],first.data['id'])
        self.assertEqual(self.create_session(data={**data,'ends_at':(self.start+timedelta(hours=2)).isoformat()}).status_code,409)
        self.assertEqual(self.create_session().status_code,409)
        self.assertEqual(TrainingSession.objects.count(),1)
        self.assertEqual(TrainingSessionChange.objects.count(),1)

    def test_list_and_individual_reads_revalidate_teacher_and_guardian_scope(self):
        row=self.session_fixture()
        other=TrainingSession.objects.create(group=self.b,starts_at=self.start,ends_at=self.start+timedelta(hours=1),created_by=self.root)
        day=timezone.localdate(self.start).isoformat()
        for person, expected in ((self.root,2),(self.teacher,1),(self.guardian,1),(self.other,1)):
            response=self.client_for(person).get('/api/entrenamientos/',{'day':day})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.data['count'],expected)
            self.assertEqual(response['Cache-Control'],'no-store')
        self.assertEqual(self.client_for(self.guardian).get(f'/api/entrenamientos/{other.pk}/').status_code,403)
        self.assertEqual(self.client_for(self.teacher).get(f'/api/entrenamientos/{other.pk}/').status_code,403)
        self.assertEqual(APIClient().get(f'/api/entrenamientos/{row.pk}/').status_code,401)
        self.link.can_view=False;self.link.save(update_fields=['can_view'])
        self.assertEqual(self.client_for(self.guardian).get(f'/api/entrenamientos/{row.pk}/').status_code,403)

    def test_cancel_creates_one_urgent_notice_for_authorized_affected_guardians(self):
        row=self.session_fixture()
        response=self.cancel(row,self.teacher)
        self.assertEqual(response.status_code,200)
        row.refresh_from_db()
        self.assertEqual(row.status,'cancelled')
        self.assertEqual(TrainingSession.objects.count(),1)
        notice=Notice.objects.get()
        self.assertTrue(notice.is_urgent)
        self.assertEqual(notice.author,self.teacher)
        self.assertEqual(CancellationRecipient.objects.values_list('guardian_id','student_id').get(),(self.guardian.pk,self.student.pk))
        self.assertEqual(self.client_for(self.guardian).get('/api/avisos/').data['count'],1)
        self.assertEqual(self.client_for(self.other).get('/api/avisos/').data['count'],0)
        self.link.can_view=False;self.link.save(update_fields=['can_view'])
        self.assertEqual(self.client_for(self.guardian).get(f'/api/avisos/{notice.pk}/').status_code,403)

    def test_cancellation_reason_ownership_scope_and_confirmation_are_checked(self):
        row=self.session_fixture()
        for person in (self.guardian,self.other):
            self.assertEqual(self.cancel(row,person).status_code,403)
        self.assertEqual(self.cancel(row,reason=' ').status_code,400)
        self.assertEqual(self.cancel(row,revision=99).status_code,409)
        row.attendance_confirmed_at=timezone.now();row.save(update_fields=['attendance_confirmed_at'])
        self.assertEqual(self.cancel(row).status_code,409)
        self.assertFalse(Notice.objects.exists())

    def test_cancel_retry_is_idempotent_and_does_not_restore_withdrawn_notice(self):
        row=self.session_fixture();request_id=str(uuid4())
        self.assertEqual(self.cancel(row,request_id=request_id).status_code,200)
        self.assertEqual(self.cancel(row,request_id=request_id).status_code,200)
        self.assertEqual(self.cancel(row,request_id=request_id,reason='Otro motivo').status_code,409)
        self.assertEqual(Notice.objects.count(),1)
        self.assertEqual(TrainingSessionChange.objects.count(),1)
        notice=Notice.objects.get()
        self.client_for(self.root).post(f'/api/avisos/{notice.pk}/retirar/',{},format='json')
        self.cancel(row,request_id=request_id)
        notice.refresh_from_db();self.assertIsNotNone(notice.withdrawn_at)

    def test_failed_notice_or_audit_rolls_back_whole_cancellation(self):
        row=self.session_fixture()
        for target in ('club.training_sessions.Notice.objects.create','club.training_sessions.TrainingSessionChange.objects.create'):
            with patch(target,side_effect=RuntimeError('synthetic failure')):
                with self.assertRaises(RuntimeError):self.cancel(row)
            row.refresh_from_db();self.assertEqual(row.status,'scheduled')
            self.assertFalse(Notice.objects.exists());self.assertFalse(CancellationRecipient.objects.exists())
            self.assertFalse(TrainingSessionCommand.objects.exists())

    def test_rc01_uses_state_at_start_not_current_state_after_withdrawal(self):
        at=timezone.now();self.start=at
        row=self.session_fixture()
        self.assertIn(self.student.pk,eligible_periods(row.starts_at,row.group_id).values_list('student_id',flat=True))
        self.assertEqual(self.withdraw().status_code,200)
        self.assertIn(self.student.pk,eligible_periods(row.starts_at,row.group_id).values_list('student_id',flat=True))
        # Entry after the scheduled start does not become eligible for that class.
        self.assertNotIn(self.second.pk,eligible_periods(row.starts_at,row.group_id).values_list('student_id',flat=True))

    def test_entry_after_start_and_state_not_habilitada_at_start_are_ineligible(self):
        row=self.session_fixture();enrollment=Enrollment.objects.get(student=self.student)
        EnrollmentChange.objects.create(enrollment=enrollment,actor=self.root,origin='registration',before_status='habilitada',
            after_status='suspendida',effective_at=self.start-timedelta(minutes=1),reason='Estado ficticio para verificación histórica')
        self.assertFalse(eligible_periods(row.starts_at,row.group_id).exists())
        self.assertEqual(self.client_for(self.guardian).get(f'/api/entrenamientos/{row.pk}/').status_code,403)

    def test_session_dates_cannot_be_edited_or_deleted_and_retry_rechecks_permission(self):
        data=self.payload_session();created=self.create_session(self.teacher,data)
        self.assignment.revoked_at=timezone.now();self.assignment.save(update_fields=['revoked_at'])
        self.assertEqual(self.create_session(self.teacher,data).status_code,403)
        path=f'/api/entrenamientos/{created.data["id"]}/'
        self.assertEqual(self.client_for(self.root).patch(path,{},format='json').status_code,405)
        self.assertEqual(self.client_for(self.root).delete(path).status_code,405)

    def test_rc01_transfer_after_start_preserves_old_eligibility_and_excludes_late_entry(self):
        self.start=timezone.now();row=self.session_fixture()
        for student,group in ((self.student,self.b),(self.second,self.a)):
            response=self.client_for(self.root).patch(f'/api/alumnas/{student.pk}/',
                {'revision':0,'group_id':group.pk,'group_change_reason':'Traslado posterior al inicio'},format='json')
            self.assertEqual(response.status_code,200)
        self.assertEqual(set(eligible_periods(row.starts_at,row.group_id).values_list('student_id',flat=True)),{self.student.pk})
        self.assertEqual(self.client_for(self.guardian).get(f'/api/entrenamientos/{row.pk}/').status_code,200)
        self.assertEqual(self.client_for(self.other).get(f'/api/entrenamientos/{row.pk}/').status_code,403)
        self.assertEqual(self.cancel(row).status_code,200)
        self.assertEqual(self.client_for(self.guardian).get('/api/avisos/').data['count'],1)
        self.assertEqual(self.client_for(self.other).get('/api/avisos/').data['count'],0)

    def test_invalid_last_calendar_day_is_rejected_without_server_error(self):
        self.assertEqual(self.client_for(self.root).get('/api/entrenamientos/',{'day':'9999-12-31'}).status_code,400)

    def test_cancelled_session_and_expired_teacher_never_allow_attendance_lock(self):
        row=self.session_fixture();self.assertEqual(self.cancel(row).status_code,200)
        with transaction.atomic(),self.assertRaises(SessionConflict):lock_for_attendance(self.teacher,row.pk)
        self.assignment.ends_at=timezone.now()-timedelta(seconds=1);self.assignment.save(update_fields=['ends_at'])
        with transaction.atomic(),self.assertRaises(PermissionDenied):lock_for_attendance(self.teacher,row.pk)
        row.refresh_from_db();self.assertIsNone(row.attendance_confirmed_at)


class SessionConcurrencyTests(SessionFixtures,TransactionTestCase):
    def setUp(self):self.prepare_sessions()

    def test_simultaneous_cancellations_publish_one_notice(self):
        row=self.session_fixture();barrier=Barrier(2)
        def send(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.cancel(row).status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:self.assertEqual(sorted(pool.map(send,(0,1))),[200,409])
        self.assertEqual(Notice.objects.count(),1)
        self.assertEqual(TrainingSessionChange.objects.count(),1)

    def test_attendance_confirmation_lock_prevents_ordinary_cancellation(self):
        row=self.session_fixture();locked=Event();release=Event()
        def confirm():
            close_old_connections()
            try:
                with transaction.atomic():
                    item=lock_for_attendance(self.teacher,row.pk)
                    item.attendance_confirmed_at=timezone.now();item.save(update_fields=['attendance_confirmed_at'])
                    locked.set();release.wait(timeout=10)
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            worker=pool.submit(confirm);self.assertTrue(locked.wait(timeout=10))
            canceller=pool.submit(self.cancel,row)
            release.set();worker.result(timeout=10)
            self.assertEqual(canceller.result(timeout=10).status_code,409)
        self.assertFalse(Notice.objects.exists())
