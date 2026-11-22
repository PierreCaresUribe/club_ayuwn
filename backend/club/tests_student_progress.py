from datetime import datetime, timedelta, timezone as utc_timezone
from unittest.mock import patch
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient
from .models import (AttendanceRecord, AttendanceSubmission, Enrollment, EnrollmentChange, Guardianship,
                     Student, StudentGroupPeriod, TeachingAssignment, TrainingSession)
from .tests_attendance import AttendanceFixtures


class StudentProgressTests(AttendanceFixtures, TestCase):
    def setUp(self): self.prepare_attendance()

    def report(self, person=None, student=None, **query):
        return self.client_for(person or self.guardian).get(f'/api/alumnas/{(student or self.student).pk}/progreso/',query)

    def session_at(self, at):
        return TrainingSession.objects.create(group=self.a,starts_at=at,ends_at=at+timedelta(hours=1),created_by=self.root)

    def mark(self, row, status='present'):
        submission=AttendanceSubmission.objects.create(session=row,author=self.teacher,confirmed_at=timezone.now(),roster_digest='1'*64)
        period=StudentGroupPeriod.objects.get(student=self.student,ends_at__isnull=True)
        record=AttendanceRecord.objects.create(submission=submission,student=self.student,enrollment=period.enrollment,
            group_period=period,status=status,updated_by=self.teacher,updated_at=timezone.now())
        row.attendance_confirmed_at=submission.confirmed_at;row.save(update_fields=['attendance_confirmed_at'])
        return record

    def broad(self, **extra):
        today=timezone.localdate()
        return {'from_date':(today-timedelta(days=2)).isoformat(),'to_date':(today+timedelta(days=2)).isoformat(),**extra}

    def test_percentage_has_explicit_denominator_and_excludes_pending_cancelled_future(self):
        self.mark(self.session_at(self.start+timedelta(minutes=1)))
        self.mark(self.session_at(self.start+timedelta(minutes=2)),'absent')
        cancelled=self.session_at(self.start+timedelta(minutes=3));self.assertEqual(self.cancel(cancelled).status_code,200)
        self.session_at(timezone.now()+timedelta(hours=1))
        response=self.report(**self.broad());self.assertEqual(response.status_code,200)
        summary=response.data['summary']
        self.assertEqual({key:summary[key] for key in ('present','absent','pending','cancelled','future','review')},
            {'present':1,'absent':1,'pending':1,'cancelled':1,'future':1,'review':0})
        self.assertEqual((summary['numerator'],summary['denominator'],summary['percentage']),(1,2,'50.0'))
        self.assertEqual(response.data['count'],5);self.assertTrue(summary['formula']);self.assertTrue(summary['exclusions'])
        self.assertEqual(response['Cache-Control'],'no-store')
        self.assertEqual(len([row for row in response.data['results'] if row['included_in_percentage']]),2)

    def test_zero_denominator_is_not_zero_percent_or_invented_absence(self):
        response=self.report(**self.broad());summary=response.data['summary']
        self.assertIsNone(summary['percentage']);self.assertEqual(summary['denominator'],0)
        self.assertEqual(summary['pending'],1);self.assertEqual(summary['absent'],0)

    def test_cancelled_class_is_excluded_and_confirmed_class_cannot_cancel(self):
        self.mark(self.session)
        self.assertEqual(self.cancel(self.session).status_code,409)
        other=self.session_at(self.start+timedelta(minutes=2));self.cancel(other)
        summary=self.report(**self.broad()).data['summary']
        self.assertEqual((summary['present'],summary['cancelled'],summary['denominator']),(1,1,1))

    def test_classes_before_membership_or_after_late_entry_are_not_invented(self):
        self.session_at(timezone.now()-timedelta(hours=4))
        new=Student.objects.create(display_name='Josefina Castro Molina',current_group=self.a)
        enrollment=Enrollment.objects.create(student=new)
        EnrollmentChange.objects.create(enrollment=enrollment,actor=self.root,before_status=None,after_status='habilitada',
            effective_at=enrollment.starts_at,reason='Alta de prueba',origin='registration')
        StudentGroupPeriod.objects.create(student=new,enrollment=enrollment,group=self.a,starts_at=enrollment.starts_at,
            opened_by=self.root,origin='registration',start_reason='Alta de prueba')
        Guardianship.objects.create(student=new,guardian=self.guardian,kind='primary',can_view=True)
        self.assertEqual(self.report(student=new,**self.broad()).data['count'],0)
        self.assertEqual(self.report(**self.broad()).data['count'],1)

    def test_transfer_after_class_start_preserves_guardian_historical_report(self):
        self.mark(self.session)
        result=self.client_for(self.root).patch(f'/api/alumnas/{self.student.pk}/',
            {'revision':0,'group_id':self.b.pk,'group_change_reason':'Cambio posterior al inicio'},format='json')
        self.assertEqual(result.status_code,200)
        report=self.report(**self.broad())
        self.assertEqual(report.data['summary']['present'],1);self.assertEqual(report.data['student']['group_name'],self.b.name)
        self.assertEqual(report.data['results'][0]['group_name'],self.a.name)
        self.assertEqual(self.report(self.teacher,**self.broad()).status_code,403)

    def test_teacher_percentage_is_limited_to_currently_authorized_class_groups(self):
        self.mark(self.session)
        self.client_for(self.root).patch(f'/api/alumnas/{self.student.pk}/',
            {'revision':0,'group_id':self.b.pk,'group_change_reason':'Traslado de prueba'},format='json')
        TeachingAssignment.objects.create(teacher=self.teacher,group=self.b,starts_at=timezone.now()-timedelta(minutes=1))
        self.assignment.revoked_at=timezone.now();self.assignment.save(update_fields=['revoked_at'])
        report=self.report(self.teacher,**self.broad())
        self.assertEqual(report.status_code,200);self.assertEqual(report.data['count'],0)
        self.assertEqual(report.data['summary']['scope_name'],'Clases de grupos actualmente autorizados')
        self.assertEqual(self.report(**self.broad()).data['summary']['present'],1)

    def test_current_tutela_faculty_revocation_and_alien_ids_deny_access(self):
        self.assertEqual(self.report(self.other).status_code,403)
        self.assertEqual(self.report(student=self.second).status_code,403)
        self.assertEqual(APIClient().get(f'/api/alumnas/{self.student.pk}/progreso/').status_code,401)
        self.link.can_view=False;self.link.save(update_fields=['can_view'])
        self.assertEqual(self.report().status_code,403)
        self.assertEqual(self.report(self.root).status_code,200)

    def test_expired_teacher_and_finalized_student_deny_current_access(self):
        self.assignment.ends_at=timezone.now()-timedelta(seconds=1);self.assignment.save(update_fields=['ends_at'])
        self.assertEqual(self.report(self.teacher).status_code,403)
        Enrollment.objects.filter(student=self.student).update(status='finalizada',ends_at=timezone.now())
        self.assertEqual(self.report().status_code,403);self.assertEqual(self.report(self.root).status_code,200)

    def test_invalid_dates_range_and_page_are_rejected(self):
        for query in ({'from_date':'2026-12-02','to_date':'2026-12-01'}, {'from_date':'2020-01-01','to_date':'2022-01-01'},
            {'from_date':'1899-01-01'}, {'to_date':'9999-12-31'}, {'page':0}, {'page':10001}, {'from_date':'invalid'}):
            self.assertEqual(self.report(**query).status_code,400)
        self.assertEqual(self.report(page=2).status_code,404)

    def test_santiago_day_boundaries_and_server_clock_determine_period(self):
        base=datetime(2026,11,20,tzinfo=utc_timezone.utc)
        Enrollment.objects.all().update(starts_at=base);EnrollmentChange.objects.all().update(effective_at=base)
        StudentGroupPeriod.objects.all().update(starts_at=base)
        Guardianship.objects.all().update(starts_at=base)
        self.session.delete()
        for at in (datetime(2026,11,21,2,59,tzinfo=utc_timezone.utc),datetime(2026,11,21,3,0,tzinfo=utc_timezone.utc),
            datetime(2026,11,22,2,59,tzinfo=utc_timezone.utc),datetime(2026,11,22,3,0,tzinfo=utc_timezone.utc)):
            self.session_at(at)
        with patch('club.student_progress.timezone.now',return_value=datetime(2026,11,22,12,tzinfo=utc_timezone.utc)):
            response=self.report(from_date='2026-11-21',to_date='2026-11-21')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['count'],2)
        self.assertTrue(all(row['starts_at_display'].startswith('21/11/2026') for row in response.data['results']))
        self.assertEqual(response.data['period']['today'],'2026-11-22')

    def test_paginated_summary_covers_entire_period_without_n_plus_one_queries(self):
        for index in range(21):self.mark(self.session_at(self.start+timedelta(seconds=index+1)),'absent' if index==0 else 'present')
        with CaptureQueriesContext(connection) as queries:response=self.report(**self.broad())
        self.assertLessEqual(len(queries),4)
        self.assertEqual(response.data['summary']['denominator'],21);self.assertEqual(response.data['summary']['percentage'],'95.2')
        self.assertEqual(len(response.data['results']),20);self.assertIsNotNone(response.data['next'])
        second=self.report(**self.broad(page=2))
        self.assertEqual(second.data['summary'],response.data['summary']);self.assertEqual(second.data['count'],22)
        self.assertEqual(len(second.data['results']),2)

    def test_correction_changes_percentage_but_preserves_denominator(self):
        record=self.mark(self.session,'absent')
        self.assertEqual(self.report().data['summary']['percentage'],'0.0')
        self.assertEqual(self.correction(record).status_code,200)
        summary=self.report().data['summary']
        self.assertEqual((summary['present'],summary['absent'],summary['denominator'],summary['percentage']),(1,0,1,'100.0'))

    def test_confirmed_class_without_student_mark_requires_review_not_absence(self):
        self.session.attendance_confirmed_at=timezone.now();self.session.save(update_fields=['attendance_confirmed_at'])
        response=self.report(**self.broad());summary=response.data['summary']
        self.assertEqual((summary['review'],summary['denominator'],summary['absent']),(1,0,0))
        self.assertEqual(response.data['results'][0]['status'],'review')

    def test_future_class_is_excluded_even_if_bad_import_contains_confirmed_mark(self):
        row=self.session_at(timezone.now()+timedelta(hours=1));self.mark(row)
        summary=self.report(**self.broad()).data['summary']
        self.assertEqual((summary['future'],summary['denominator']),(1,0))

    def test_response_is_readonly_and_minimizes_other_student_and_profile_data(self):
        path=f'/api/alumnas/{self.student.pk}/progreso/'
        self.assertEqual(self.client_for(self.root).post(path,{},format='json').status_code,405)
        response=self.report(**self.broad())
        for value in (self.second.display_name,self.teacher.username,'contact_phone','birth_date','reason','run'):
            self.assertNotIn(value,str(response.data))
        self.assertEqual(response.data['summary']['pending'],1)
