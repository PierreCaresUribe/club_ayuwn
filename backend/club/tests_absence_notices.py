from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from config.time_display import club_timezone
from .models import (AbsenceNotice, AbsenceNoticeEvent, AttendanceRecord, AttendanceSubmission,
    Enrollment, Guardianship, StudentGroupPeriod, TeachingAssignment)
from .tests_attendance import AttendanceFixtures


class AbsenceFixtures(AttendanceFixtures):
    def prepare_absences(self):
        self.prepare_attendance();self.link.can_justify_absence=True;self.link.save(update_fields=['can_justify_absence'])
        self.day=timezone.localdate(timezone=club_timezone())
        self.class_day=timezone.localdate(self.session.starts_at,club_timezone())

    def notify(self,person=None,**extra):
        return self.client_for(person or self.guardian).post('/api/ausencias/',{
            'request_id':str(uuid4()),'student_id':self.student.pk,
            'from_date':self.day.isoformat(),'to_date':self.day.isoformat(),**extra},format='json')

    def listed(self,person=None,**query):return self.client_for(person or self.guardian).get('/api/ausencias/',query)

    def class_notice(self,**extra):return self.notify(from_date=self.class_day.isoformat(),to_date=self.class_day.isoformat(),**extra)


class AbsenceNoticeTests(AbsenceFixtures,TestCase):
    def setUp(self):self.prepare_absences()

    def test_future_notice_without_reason_records_server_actor_dates_and_no_attendance(self):
        before=timezone.now();day=(self.day+timedelta(days=2)).isoformat()
        response=self.notify(from_date=day,to_date=day)
        self.assertEqual(response.status_code,201);row=AbsenceNotice.objects.get()
        self.assertEqual(row.reason,'');self.assertEqual(row.author,self.guardian);self.assertEqual(row.guardianship,self.link)
        self.assertGreaterEqual(row.created_at,before);self.assertEqual(response.data['timing'],'anticipated')
        self.assertEqual(row.registration_event.actor,self.guardian)
        self.assertEqual(row.registration_event.effective_at,row.created_at)
        self.assertFalse(AttendanceRecord.objects.exists());self.assertFalse(AttendanceSubmission.objects.exists())
        self.assertEqual(response['Cache-Control'],'no-store')

    def test_past_today_and_mixed_notices_keep_original_registration_classification(self):
        past=(self.day-timedelta(days=2)).isoformat();future=(self.day+timedelta(days=2)).isoformat()
        self.assertEqual(self.notify(from_date=past,to_date=past).data['timing'],'retrospective')
        self.assertEqual(self.notify().data['timing'],'same_day')
        result=self.notify(from_date=self.day.isoformat(),to_date=future)
        self.assertEqual(result.data['timing'],'mixed')
        future_row=self.notify(from_date=future,to_date=future)
        later=timezone.now()+timedelta(days=10)
        with patch('club.absence_notices.timezone.now',return_value=later):
            data=self.listed().data['results']
        self.assertEqual(next(row for row in data if row['id']==future_row.data['id'])['timing'],'anticipated')

    def test_can_view_does_not_grant_faculty_to_notify(self):
        self.link.can_justify_absence=False;self.link.save(update_fields=['can_justify_absence'])
        self.assertEqual(self.notify().status_code,403)
        result=self.listed();self.assertFalse(result.data['can_create']);self.assertFalse(result.data['students'][0]['can_notify'])

    def test_notify_only_can_create_and_read_own_notices_without_sports_consultation(self):
        self.link.can_view=False;self.link.save(update_fields=['can_view'])
        self.assertEqual(self.notify().status_code,201);self.assertEqual(self.listed().data['count'],1)
        self.assertTrue(self.listed().data['students'][0]['can_notify'])
        self.assertEqual(self.client_for(self.guardian).get(f'/api/alumnas/{self.student.pk}/progreso/').status_code,403)
        self.assertEqual(self.client_for(self.guardian).get(f'/api/alumnas/{self.student.pk}/').status_code,403)

    def test_admin_and_teacher_cannot_register_or_impersonate_guardian(self):
        for person in (self.root,self.teacher):self.assertEqual(self.notify(person).status_code,403)
        for extra in ({'author':self.other.pk},{'source':'phone'},{'created_at':timezone.now().isoformat()},
            {'certificate':'fake.pdf'},{'attachment':'data'},{'timing':'anticipated'},{'attendance_status':'present'}):
            self.assertEqual(self.notify(**extra).status_code,400)
        self.assertFalse(AbsenceNotice.objects.exists())

    def test_alien_student_and_unauthed_requests_do_not_expose_or_write_notices(self):
        self.assertEqual(self.notify(student_id=self.second.pk).status_code,403)
        self.assertEqual(self.listed(student_id=self.second.pk).status_code,403)
        from rest_framework.test import APIClient
        self.assertEqual(APIClient().get('/api/ausencias/').status_code,401)
        self.assertFalse(AbsenceNotice.objects.exists())

    def test_revoked_expired_or_future_tutela_blocks_writes_and_own_history(self):
        self.notify();self.link.revoked_at=timezone.now();self.link.save(update_fields=['revoked_at'])
        self.assertEqual(self.notify().status_code,403);self.assertEqual(self.listed().data['count'],0)
        self.assertEqual(self.listed(student_id=self.student.pk).status_code,403)
        self.link.revoked_at=None;self.link.ends_at=timezone.now();self.link.save(update_fields=['revoked_at','ends_at'])
        self.assertEqual(self.notify().status_code,403)
        self.link.ends_at=None;self.link.starts_at=timezone.now()+timedelta(days=1);self.link.save(update_fields=['ends_at','starts_at'])
        self.assertEqual(self.notify().status_code,403)

    def test_partial_faculty_revocation_preserves_consultation_but_blocks_new_notice(self):
        self.notify();self.link.can_justify_absence=False;self.link.save(update_fields=['can_justify_absence'])
        self.assertEqual(self.listed().data['count'],1);self.assertFalse(self.listed().data['can_create'])
        self.assertEqual(self.notify().status_code,403)

    def test_notify_only_loses_own_consultation_when_faculty_is_revoked(self):
        self.link.can_view=False;self.link.save(update_fields=['can_view']);self.notify()
        self.link.can_justify_absence=False;self.link.save(update_fields=['can_justify_absence'])
        self.assertEqual(self.listed().data['count'],0);self.assertEqual(self.listed().data['students'],[])

    def test_invalid_dates_range_before_birth_and_oversized_reason_rejected(self):
        for extra in ({'from_date':'invalid'}, {'from_date':'2026-12-02','to_date':'2026-12-01'},
            {'from_date':'1899-01-01'}, {'to_date':'9999-12-31'}, {'from_date':'2000-01-01','to_date':'2000-01-01'},
            {'from_date':(self.day-timedelta(days=366)).isoformat()}, {'reason':'x'*301}):
            self.assertEqual(self.notify(**extra).status_code,400)
        self.assertFalse(AbsenceNotice.objects.exists())

    def test_idempotence_and_changed_payload_do_not_duplicate_or_overwrite(self):
        request=str(uuid4());first=self.notify(request_id=request,reason='Motivo de prueba')
        self.assertEqual(self.notify(request_id=request,reason='Motivo de prueba').data,first.data)
        self.assertEqual(self.notify(request_id=request,reason='Otro motivo').status_code,409)
        self.assertEqual((AbsenceNotice.objects.count(),AbsenceNoticeEvent.objects.count()),(1,1))

    def test_same_period_with_another_request_is_rejected_without_erasing_history(self):
        self.notify();self.assertEqual(self.notify(reason='Segundo envío').status_code,409)
        self.assertEqual(AbsenceNotice.objects.count(),1);self.assertEqual(AbsenceNoticeEvent.objects.count(),1)

    def test_retries_revalidate_permission_before_returning_old_notice(self):
        request=str(uuid4());self.notify(request_id=request)
        self.link.can_justify_absence=False;self.link.save(update_fields=['can_justify_absence'])
        self.assertEqual(self.notify(request_id=request).status_code,403)

    def test_reason_visible_only_to_author_and_admin_not_teacher_or_other_guardian(self):
        self.notify(reason='Motivo personal de prueba')
        Guardianship.objects.create(student=self.student,guardian=self.other,kind='secondary',can_view=True)
        self.assertEqual(self.listed().data['results'][0]['reason'],'Motivo personal de prueba')
        self.assertEqual(self.listed(self.root).data['results'][0]['reason'],'Motivo personal de prueba')
        self.assertIsNone(self.listed(self.teacher).data['results'][0]['reason'])
        self.assertIsNone(self.listed(self.other).data['results'][0]['reason'])
        self.assertNotIn('birth_date',str(self.listed().data));self.assertNotIn(self.guardian.username,str(self.listed().data))

    def test_teacher_dates_are_clipped_to_authorized_group_periods(self):
        end_day=self.day+timedelta(days=2)
        self.notify(to_date=end_day.isoformat())
        boundary=datetime.combine(self.day+timedelta(days=1),time.min,tzinfo=club_timezone())
        period=StudentGroupPeriod.objects.get(student=self.student,ends_at__isnull=True)
        period.ends_at=boundary;period.closed_by=self.root;period.end_reason='Traslado de prueba'
        period.save(update_fields=['ends_at','closed_by','end_reason'])
        StudentGroupPeriod.objects.create(student=self.student,enrollment=period.enrollment,group=self.b,starts_at=boundary,
            opened_by=self.root,origin='transfer',start_reason='Traslado de prueba')
        data=self.listed(self.teacher).data['results'][0]
        self.assertEqual(data['periods'][0]['to_date'],self.day.isoformat())
        self.assertNotIn(end_day.isoformat(),str(data));self.assertNotIn('from_date',data)
        self.assertEqual(data['scope_label'],'Fechas de grupos autorizados')

    def test_teacher_assignment_expiry_revokes_notice_consultation(self):
        self.notify();self.assertEqual(self.listed(self.teacher).data['count'],1)
        self.assignment.ends_at=timezone.now()-timedelta(seconds=1);self.assignment.save(update_fields=['ends_at'])
        self.assertEqual(self.listed(self.teacher).data['count'],0)
        self.assertEqual(self.listed(self.teacher,student_id=self.student.pk).status_code,403)

    def test_notice_does_not_confirm_pending_attendance(self):
        self.class_notice();roster=self.roster().data['records'][0]
        self.assertEqual(roster['absence_notice_state'],'pending');self.assertEqual(roster['absence_notice_count'],1)
        self.assertIsNone(roster['status']);self.assertFalse(AttendanceRecord.objects.exists())

    def test_correction_updates_applicability_without_changing_notice_or_audit(self):
        self.class_notice();self.confirm();record=AttendanceRecord.objects.get(student=self.student)
        row=AbsenceNotice.objects.get();snapshot=(row.from_date,row.to_date,row.created_at,row.reason)
        self.assertEqual(self.roster().data['records'][0]['absence_notice_state'],'applicable')
        self.assertEqual(self.correction(record).status_code,200)
        self.assertEqual(self.roster().data['records'][0]['absence_notice_state'],'not_applicable')
        record.refresh_from_db();self.assertEqual(self.correction(record,status='absent').status_code,200)
        self.assertEqual(self.roster().data['records'][0]['absence_notice_state'],'applicable')
        row.refresh_from_db();self.assertEqual((row.from_date,row.to_date,row.created_at,row.reason),snapshot)
        self.assertEqual(AbsenceNoticeEvent.objects.count(),1)

    def test_class_context_is_minimal_and_guardian_never_receives_other_students_notice(self):
        self.class_notice(reason='Privado incluso para contexto de clase')
        other_link=Guardianship.objects.get(student=self.second,guardian=self.other)
        other_link.can_justify_absence=True;other_link.save(update_fields=['can_justify_absence'])
        self.notify(self.other,student_id=self.second.pk,from_date=self.class_day.isoformat(),to_date=self.class_day.isoformat())
        result=self.roster(self.guardian).data['records']
        self.assertEqual(len(result),1);self.assertEqual(result[0]['absence_notice_count'],1)
        self.assertNotIn('reason',result[0]['absence_notices'][0]);self.assertNotIn(self.second.display_name,str(result))

    def test_progress_notice_indicator_does_not_change_denominator_or_attendance(self):
        self.confirm();path=f'/api/alumnas/{self.student.pk}/progreso/'
        before=self.client_for(self.guardian).get(path).data['summary']
        self.class_notice();after=self.client_for(self.guardian).get(path).data
        self.assertEqual(after['summary'],before);self.assertTrue(after['results'][0]['has_absence_notice'])
        self.assertEqual(AttendanceRecord.objects.get(student=self.student).status,'absent')

    def test_cancelled_class_and_notice_never_generate_marks(self):
        self.class_notice();self.assertEqual(self.cancel(self.session).status_code,200)
        self.assertFalse(AttendanceRecord.objects.exists());self.assertEqual(self.listed().data['count'],1)
        data=self.client_for(self.guardian).get(f'/api/alumnas/{self.student.pk}/progreso/').data
        self.assertEqual(data['summary']['denominator'],0);self.assertEqual(data['summary']['cancelled'],1)

    def test_class_context_is_bounded_to_three_notices_and_reports_total(self):
        for days in range(4):self.notify(from_date=(self.class_day-timedelta(days=days)).isoformat(),to_date=self.class_day.isoformat())
        context=self.roster().data['records'][0]
        self.assertEqual(len(context['absence_notices']),3);self.assertEqual(context['absence_notice_count'],4)

    def test_audit_failure_rolls_back_whole_notice(self):
        with patch('club.absence_notices.AbsenceNoticeEvent.objects.create',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.notify()
        self.assertFalse(AbsenceNotice.objects.exists());self.assertFalse(AbsenceNoticeEvent.objects.exists())

    def test_finalized_or_not_started_enrollment_blocks_new_notice(self):
        self.notify();Enrollment.objects.filter(student=self.student).update(status='finalizada',ends_at=timezone.now())
        self.assertEqual(self.notify().status_code,403);self.assertEqual(self.listed().data['count'],0)
        self.assertEqual(self.listed(self.root).data['count'],1)

    def test_sql_constraints_and_no_update_delete_endpoints_preserve_history(self):
        self.notify();row=AbsenceNotice.objects.get()
        for changes in ({'from_date':row.to_date+timedelta(days=1)},{'source':'tel'}):
            with self.assertRaises(IntegrityError),transaction.atomic():AbsenceNotice.objects.filter(pk=row.pk).update(**changes)
        self.assertEqual(self.client_for(self.guardian).delete('/api/ausencias/').status_code,405)
        self.assertEqual(self.client_for(self.guardian).patch('/api/ausencias/',{},format='json').status_code,405)
        self.assertEqual(AbsenceNotice.objects.count(),1)

    def test_paginated_consultation_preserves_other_guardians_scope(self):
        for days in range(21):
            day=(self.day+timedelta(days=days)).isoformat();self.assertEqual(self.notify(from_date=day,to_date=day).status_code,201)
        first=self.listed();second=self.listed(page=2)
        self.assertEqual(first.data['count'],21);self.assertEqual(len(first.data['results']),20)
        self.assertEqual(len(second.data['results']),1)
        self.assertEqual(self.listed(self.other).data['count'],0)


class AbsenceNoticeConcurrencyTests(AbsenceFixtures,TransactionTestCase):
    def setUp(self):self.prepare_absences()
    def together(self,first,second):
        barrier=Barrier(2)
        def run(fn):
            close_old_connections()
            try:barrier.wait(timeout=10);return fn().status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:return list(pool.map(run,(first,second)))

    def test_concurrent_retries_register_one_notice_and_audit(self):
        request=str(uuid4())
        self.assertEqual(sorted(self.together(lambda:self.notify(request_id=request),lambda:self.notify(request_id=request))),[200,201])
        self.assertEqual((AbsenceNotice.objects.count(),AbsenceNoticeEvent.objects.count()),(1,1))

    def test_concurrent_new_requests_for_same_dates_do_not_duplicate(self):
        self.assertEqual(sorted(self.together(lambda:self.notify(),lambda:self.notify())),[201,409])
        self.assertEqual((AbsenceNotice.objects.count(),AbsenceNoticeEvent.objects.count()),(1,1))
