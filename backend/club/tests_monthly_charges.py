from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from accounts.models import AuthSession, User, UserRole
from accounts.tokens import issue_access_token
from config.time_display import club_timezone
from .models import Enrollment, MonthlyCharge, MonthlyChargeEvent, MonthlyTariff, StudentGroupPeriod
from .monthly_charges import calculation
from .tests_tariffs import TariffFixtures


class ChargeFixtures(TariffFixtures):
    def prepare(self):
        self.people()
        self.now = datetime(2026,11,22,12,tzinfo=club_timezone())
        clock = patch('club.monthly_charges.billing_now', side_effect=lambda: self.now)
        clock.start(); self.addCleanup(clock.stop)
        self.start = datetime(2026,11,16,12,tzinfo=club_timezone())
        Enrollment.objects.filter(student=self.student).update(starts_at=self.start)
        self.enrollment = Enrollment.objects.get(student=self.student)
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=self.start)
        self.configure()
        self.client = self.client_for(self.root)
        self.preview_path = f'/api/alumnas/{self.student.pk}/mensualidades/vista-previa/'
        self.issue_path = f'/api/alumnas/{self.student.pk}/mensualidades/emitir/'

    def preview(self, person=None, **query):
        return self.client_for(person or self.root).get(self.preview_path, {'month':'2026-11','due_day':5,**query})

    def issue(self, token=None, request_id=None, person=None, **extra):
        token = token if token is not None else self.preview().data['preview_token']
        return self.client_for(person or self.root).post(self.issue_path, {'preview_token':token,'request_id':request_id or str(uuid4()),**extra}, format='json')


class MonthlyChargeTests(ChargeFixtures, TestCase):
    def setUp(self): self.prepare()

    def test_midmonth_inclusive_days_and_late_due_are_server_calculated(self):
        preview = self.preview(); self.assertTrue(preview.data['can_issue'])
        result = preview.data['calculation']
        self.assertEqual((result['base_amount'],result['amount'],result['covered_days'],result['days_in_month']), (30000,15000,15,30))
        self.assertEqual(result['due_date'],'2026-11-27'); self.assertTrue(result['late_issue'])
        self.assertFalse(MonthlyCharge.objects.exists())
        response = self.issue(preview.data['preview_token']); self.assertEqual(response.status_code,201)
        row = MonthlyCharge.objects.get(); event = MonthlyChargeEvent.objects.get()
        self.assertEqual((row.amount,row.due_date,row.issued_by),(15000,date(2026,11,27),self.root))
        self.assertEqual((event.actor,event.charge),(self.root,row)); self.assertFalse(response.data['charge']['can_pay_online'])

    def test_normal_due_day_and_month_end_clamp_use_calendar_days(self):
        self.now = datetime(2026,11,1,12,tzinfo=club_timezone())
        Enrollment.objects.filter(pk=self.enrollment.pk).update(starts_at=self.now)
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=self.now)
        self.assertEqual(self.preview().data['calculation']['due_date'],'2026-11-05')
        self.assertEqual(self.preview(due_day=31).data['calculation']['due_date'],'2026-11-30')

    def test_entire_month_and_leap_february_round_half_up_consistently(self):
        start = datetime(2024,2,29,12,tzinfo=club_timezone())
        Enrollment.objects.filter(pk=self.enrollment.pk).update(starts_at=start)
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=start)
        self.configure(month='2024-02',amount=1000)
        result = calculation(self.student,date(2024,2,1),5,now=self.now)
        self.assertEqual((result['covered_days'],result['days_in_month'],result['amount']),(1,29,34))
        self.configure(month='2026-12',amount=30001)
        result = calculation(self.student,date(2026,12,1),5,now=datetime(2026,12,1,12,tzinfo=club_timezone()))
        self.assertEqual((result['covered_days'],result['amount']),(31,30001))
        self.configure(month='2026-11',revision=1,amount=3)
        self.assertEqual(calculation(self.student,date(2026,11,1),5,now=self.now)['amount'],3)

    def test_half_peso_rounds_up_and_small_positive_base_can_round_to_zero_without_claiming_scholarship(self):
        self.configure(revision=1,amount=1)
        self.assertEqual(self.preview().data['calculation']['amount'],1)
        last = datetime(2026,11,30,12,tzinfo=club_timezone())
        self.now = last
        Enrollment.objects.filter(pk=self.enrollment.pk).update(starts_at=last)
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=last)
        response = self.issue(); self.assertEqual(response.data['charge']['amount'],0)
        self.assertEqual(response.data['charge']['status_name'],'Sin cobro por redondeo')

    def test_individual_priority_and_zero_scholarship_are_recorded_without_electronic_order(self):
        self.individual(amount=0)
        result = self.issue().data['charge']
        self.assertEqual((result['source'],result['amount'],result['status_name']),('student',0,'Beca completa'))
        self.assertFalse(result['payable']); self.assertFalse(result['can_pay_online'])

    def test_transfer_midmonth_uses_original_group_and_next_month_uses_new_group(self):
        old = StudentGroupPeriod.objects.get(student=self.student)
        moved = datetime(2026,11,20,12,tzinfo=club_timezone())
        old.ends_at=moved;old.closed_by=self.root;old.end_reason='Traslado de prueba';old.save()
        StudentGroupPeriod.objects.create(student=self.student,enrollment=self.enrollment,group=self.b,starts_at=moved,opened_by=self.root,origin='transfer',start_reason='Traslado de prueba')
        self.student.current_group=self.b;self.student.save(update_fields=['current_group'])
        self.configure(target_id=self.b.pk,amount=60000)
        current = self.preview().data['calculation']
        self.assertEqual((current['group_id'],current['base_amount']),(self.a.pk,30000))
        self.configure(target_id=self.b.pk,month='2026-12',amount=65000)
        later = calculation(self.student,date(2026,12,1),5,now=datetime(2026,12,2,12,tzinfo=club_timezone()))
        self.assertEqual((later['group_id'],later['base_amount']),(self.b.pk,65000))

    def test_issued_amount_due_and_sources_are_immutable_after_tariff_changes(self):
        self.issue(); row = MonthlyCharge.objects.get(); before = (row.amount,row.due_date,row.snapshot)
        self.configure(revision=1,amount=60000); self.individual(amount=0)
        row.refresh_from_db(); self.assertEqual((row.amount,row.due_date,row.snapshot),before)
        preview = self.preview(due_day=20).data
        self.assertFalse(preview['can_issue']); self.assertEqual(preview['existing']['amount'],15000)

    def test_stale_tariff_or_student_revision_or_midnight_requires_new_preview(self):
        token = self.preview().data['preview_token']; self.configure(revision=1,amount=50000)
        self.assertEqual(self.issue(token).status_code,409)
        token = self.preview().data['preview_token']
        self.student.revision+=1;self.student.save(update_fields=['revision'])
        self.assertEqual(self.issue(token).status_code,409)
        token = self.preview().data['preview_token']; self.now += timedelta(days=1)
        self.assertEqual(self.issue(token).status_code,409); self.assertFalse(MonthlyCharge.objects.exists())

    def test_forged_actor_amount_due_status_and_token_cannot_issue(self):
        token = self.preview().data['preview_token']
        for extra in ({'amount':1},{'due_date':'2029-01-01'},{'issued_by':self.root.pk},{'status':'paid'}):
            self.assertEqual(self.issue(token,**extra).status_code,400)
        self.assertEqual(self.issue('forged-token').status_code,409)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_expired_preview_denied_but_exact_receipt_replay_survives_expiry(self):
        token = self.preview().data['preview_token']; request = str(uuid4())
        from django.core import signing
        with patch('club.monthly_charges.signing.loads',side_effect=signing.SignatureExpired()):
            self.assertEqual(self.issue(token,request).status_code,409)
        self.issue(token,request)
        with patch('club.monthly_charges.signing.loads',side_effect=signing.SignatureExpired()):
            self.assertEqual(self.issue(token,request).status_code,200)
        self.assertEqual((MonthlyCharge.objects.count(),MonthlyChargeEvent.objects.count()),(1,1))

    def test_different_uuid_cannot_duplicate_same_student_month_and_changed_retry_conflicts(self):
        token = self.preview().data['preview_token']; request = str(uuid4())
        self.issue(token,request)
        self.assertEqual(self.issue(token).status_code,409)
        self.assertEqual(self.issue(token+'changed',request).status_code,409)
        self.assertEqual(MonthlyCharge.objects.count(),1)

    def test_preview_is_bound_to_actor_and_student(self):
        token = self.preview().data['preview_token']
        second = User.objects.create(username='administracion.alterna',role=UserRole.SUPER_ADMIN,password='!')
        self.tokens[second.pk]=issue_access_token(AuthSession.objects.create(user=second,expires_at=timezone.now()+timedelta(minutes=10)))
        self.assertEqual(self.issue(token,person=second).status_code,409)
        path = self.issue_path.replace(f'/{self.student.pk}/',f'/{self.second.pk}/')
        self.assertEqual(self.client.post(path,{'preview_token':token,'request_id':str(uuid4())},format='json').status_code,409)

    def test_missing_tariff_or_historical_group_blocks_instead_of_inventing_amount(self):
        MonthlyTariff.objects.all().update(month=date(2026,10,1))
        self.assertFalse(self.preview().data['can_issue'])
        self.configure()
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=self.start+timedelta(days=2),origin='initialization',opened_by=None)
        self.assertFalse(self.preview().data['can_issue'])
        self.individual(amount=10000)
        self.assertTrue(self.preview().data['can_issue'])

    def test_future_month_and_finalized_suspended_or_reentry_period_require_review(self):
        self.assertFalse(self.preview(month='2026-12').data['can_issue'])
        Enrollment.objects.filter(pk=self.enrollment.pk).update(status='suspendida')
        self.assertFalse(self.preview().data['can_issue'])
        Enrollment.objects.filter(pk=self.enrollment.pk).update(status='finalizada',ends_at=self.now)
        self.assertFalse(self.preview().data['can_issue'])
        Enrollment.objects.create(student=self.student, starts_at=self.now)
        self.assertFalse(self.preview().data['can_issue'])

    def test_only_root_can_preview_or_issue_teacher_cannot_read_financial_data(self):
        token = self.preview().data['preview_token']
        for person in (self.teacher,self.guardian):
            self.assertEqual(self.preview(person).status_code,403)
            self.assertEqual(self.issue(token,person=person).status_code,403)
            self.assertEqual(self.client_for(person).get('/api/mensualidades/opciones/').status_code,403)
        self.assertEqual(self.client_for(self.teacher).get('/api/mensualidades/').status_code,403)

    def test_guardian_requires_current_can_pay_independently_of_can_view_and_cannot_see_alien_student(self):
        self.issue()
        self.assertEqual(self.client_for(self.guardian).get('/api/mensualidades/').data['count'],0)
        self.link.can_pay=True;self.link.can_view=False;self.link.save(update_fields=['can_pay','can_view'])
        result=self.client_for(self.guardian).get('/api/mensualidades/')
        self.assertEqual(result.data['count'],1);self.assertFalse(result.data['can_issue'])
        self.assertNotIn('snapshot',result.data['results'][0]);self.assertNotIn('issued_by',result.data['results'][0])
        self.assertEqual(result['Cache-Control'],'no-store')
        self.assertEqual(self.client_for(self.other).get(f'/api/mensualidades/?student_id={self.student.pk}').status_code,404)
        self.link.can_pay=False;self.link.save(update_fields=['can_pay'])
        self.assertEqual(self.client_for(self.guardian).get('/api/mensualidades/').data['count'],0)

    def test_expired_or_revoked_tutela_hides_debt_and_disabling_admin_blocks_replay(self):
        token=self.preview().data['preview_token'];request=str(uuid4());self.issue(token,request)
        self.link.can_pay=True;self.link.revoked_at=timezone.now();self.link.save(update_fields=['can_pay','revoked_at'])
        self.assertEqual(self.client_for(self.guardian).get('/api/mensualidades/').data['count'],0)
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(self.issue(token,request).status_code,401)

    def test_future_and_ended_tutela_do_not_authorize_financial_consultation(self):
        self.issue()
        self.link.can_pay=True;self.link.starts_at=timezone.now()+timedelta(days=1)
        self.link.save(update_fields=['can_pay','starts_at'])
        self.assertEqual(self.client_for(self.guardian).get('/api/mensualidades/').data['count'],0)
        self.link.starts_at=timezone.now()-timedelta(days=1);self.link.ends_at=timezone.now()
        self.link.save(update_fields=['starts_at','ends_at'])
        self.assertEqual(self.client_for(self.guardian).get('/api/mensualidades/').data['count'],0)

    def test_issue_audit_failure_rolls_back_and_no_update_delete_endpoints_exist(self):
        token=self.preview().data['preview_token']
        with patch('club.monthly_charges.MonthlyChargeEvent.objects.create',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError): self.issue(token)
        self.assertFalse(MonthlyCharge.objects.exists());self.assertFalse(MonthlyChargeEvent.objects.exists())
        self.assertEqual(self.client.delete(self.issue_path).status_code,405)
        self.assertEqual(self.client.patch(self.issue_path,{},format='json').status_code,405)

    def test_late_state_uses_server_date_without_changing_enrollment_or_permissions(self):
        self.issue();before=Enrollment.objects.get(pk=self.enrollment.pk).status
        row=MonthlyCharge.objects.get()
        from .monthly_charges import charge_data
        self.assertEqual(charge_data(row,today=row.due_date)['status'],'pending')
        self.assertEqual(charge_data(row,today=row.due_date+timedelta(days=1))['status'],'overdue')
        self.assertEqual(Enrollment.objects.get(pk=self.enrollment.pk).status,before)
        self.link.refresh_from_db();self.assertFalse(self.link.can_pay)

    def test_sql_unicity_amount_and_due_constraints_reject_invalid_debt(self):
        self.issue();row=MonthlyCharge.objects.get()
        for changes in ({'amount':row.base_amount+1},{'covered_days':0},{'due_day':32},{'due_date':date(2026,11,1)},{'month':date(2026,11,2)}):
            with self.assertRaises(IntegrityError),transaction.atomic():MonthlyCharge.objects.filter(pk=row.pk).update(**changes)


class ChargeConcurrencyTests(ChargeFixtures,TransactionTestCase):
    def setUp(self):self.prepare()
    def together(self,first,second):
        barrier=Barrier(2)
        def run(fn):
            close_old_connections()
            try:barrier.wait(timeout=10);return fn().status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:return sorted(pool.map(run,(first,second)))

    def test_concurrent_replay_issues_one_monthly_charge(self):
        token=self.preview().data['preview_token'];request=str(uuid4())
        self.assertEqual(self.together(lambda:self.issue(token,request),lambda:self.issue(token,request)),[200,201])
        self.assertEqual((MonthlyCharge.objects.count(),MonthlyChargeEvent.objects.count()),(1,1))

    def test_concurrent_different_requests_cannot_duplicate_student_month(self):
        token=self.preview().data['preview_token']
        self.assertEqual(self.together(lambda:self.issue(token),lambda:self.issue(token)),[201,409])
        self.assertEqual(MonthlyCharge.objects.count(),1)

    def test_tariff_change_and_issue_are_serialized_with_no_stale_amount_accepted(self):
        token=self.preview().data['preview_token']
        result=self.together(lambda:self.issue(token),lambda:self.configure(revision=1,amount=60000))
        self.assertIn(result,([201,201],[201,409]))
        if MonthlyCharge.objects.exists():self.assertEqual(MonthlyCharge.objects.get().amount,15000)

    def test_withdrawal_and_issue_serialize_without_creating_debt_after_retirement(self):
        token=self.preview().data['preview_token']
        def withdraw():
            return self.client_for(self.root).post(f'/api/alumnas/{self.student.pk}/retirar/',
                {'request_id':str(uuid4()),'enrollment_id':str(self.enrollment.pk),'revision':self.student.revision,'reason':'Retiro sintético de prueba'},format='json')
        result=self.together(lambda:self.issue(token),withdraw)
        self.assertIn(result,([200,201],[200,409]))
        self.enrollment.refresh_from_db();self.assertEqual(self.enrollment.status,'finalizada')
        self.assertLessEqual(MonthlyCharge.objects.count(),1)
