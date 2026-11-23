import io,json
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
from django.core.management import call_command
from django.db import IntegrityError,close_old_connections,connections,transaction
from django.test import TestCase,TransactionTestCase
from config.time_display import club_timezone
from .models import ExtraordinaryCharge,ExtraordinaryChargeEvent,MonthlyCharge,MonthlyTariff,StudentGroupPeriod,Enrollment
from .extraordinary_charges import collection_dates,extraordinary_data
from .tests_monthly_charges import ChargeFixtures


class ExtraFixtures(ChargeFixtures):
    def prepare(self):
        super().prepare()
        clock=patch('club.extraordinary_charges.billing_now',side_effect=lambda:self.now)
        clock.start();self.addCleanup(clock.stop)

    def register(self,person=None,**changes):
        next_month=date(self.now.year+(self.now.month==12),1 if self.now.month==12 else self.now.month+1,1)
        data={'request_id':str(uuid4()),'student_id':self.student.pk,'concept':'Ingreso parcial de noviembre',
            'purpose':'entry','period':'2026-11','amount':12000,'reason':'Monto autorizado para demostración',
            'timing':'immediate','due_day':5,'expected_collection_month':(next_month if changes.get('timing')=='next_month' else self.now.date().replace(day=1)).strftime('%Y-%m'),**changes}
        return self.client_for(person or self.root).post('/api/cobros-extraordinarios/',data,format='json')


class ExtraordinaryTests(ExtraFixtures,TestCase):
    def setUp(self):self.prepare()

    def test_manual_amount_is_not_derived_from_days_or_tariff_and_audit_is_atomic(self):
        entry=datetime(2026,11,16,12,tzinfo=club_timezone())
        Enrollment.objects.filter(pk=self.enrollment.pk).update(starts_at=entry)
        result=self.register();self.assertEqual(result.status_code,201)
        row=ExtraordinaryCharge.objects.get();self.assertEqual(row.amount,12000)
        self.assertEqual(row.period,date(2026,11,1));self.assertEqual(row.due_date,date(2026,11,22))
        self.assertEqual(ExtraordinaryChargeEvent.objects.get().actor,self.root)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_next_month_keeps_concepts_separate_without_modifying_ordinary_tariff(self):
        self.register(timing='next_month')
        self.register(purpose='other',concept='Inscripción torneo de verano',amount=5000,timing='next_month')
        rows=list(ExtraordinaryCharge.objects.order_by('amount'))
        self.assertEqual([r.amount for r in rows],[5000,12000])
        self.assertTrue(all(r.collection_month==date(2026,12,1) and r.due_date==date(2026,12,5) for r in rows))
        self.assertEqual(ExtraordinaryChargeEvent.objects.count(),2)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_next_month_year_boundary_short_month_and_not_payable_early(self):
        month,due=collection_dates('next_month',31,today=date(2026,12,23))
        self.assertEqual((month,due),(date(2027,1,1),date(2027,1,31)))
        self.assertEqual(collection_dates('next_month',31,today=date(2028,1,30))[1],date(2028,2,29))
        self.register(timing='next_month');row=ExtraordinaryCharge.objects.get()
        data=extraordinary_data(row,self.root,today=date(2026,11,23))
        self.assertEqual(data['status'],'scheduled');self.assertFalse(data['payable'])

    def test_guardian_requires_can_pay_and_never_sees_private_authorization_reason(self):
        self.register()
        self.assertEqual(self.client_for(self.guardian).get('/api/cobros-extraordinarios/').data['count'],0)
        self.link.can_pay=True;self.link.can_view=False;self.link.save(update_fields=['can_pay','can_view'])
        result=self.client_for(self.guardian).get('/api/cobros-extraordinarios/')
        self.assertEqual(result.data['count'],1);self.assertIsNone(result.data['results'][0]['reason'])
        self.assertFalse(result.data['can_create']);self.assertEqual(result['Cache-Control'],'no-store')
        self.assertEqual(self.client_for(self.other).get(f'/api/cobros-extraordinarios/?student_id={self.student.pk}').status_code,404)
        self.link.revoked_at=self.now;self.link.save(update_fields=['revoked_at'])
        self.assertEqual(self.client_for(self.guardian).get('/api/cobros-extraordinarios/').data['count'],0)

    def test_teacher_and_guardian_cannot_register_and_teacher_cannot_consult(self):
        for person in (self.teacher,self.guardian):self.assertEqual(self.register(person).status_code,403)
        self.assertEqual(self.client_for(self.teacher).get('/api/cobros-extraordinarios/').status_code,403)
        self.assertFalse(ExtraordinaryCharge.objects.exists())

    def test_required_concept_period_reason_positive_clp_and_strict_fields(self):
        for changes in ({'amount':0},{'amount':1.5},{'amount':True},{'amount':-1},{'concept':' '},{'reason':' '},
            {'period':'2026-13'},{'issued_at':'2020-01-01'},{'due_date':'2020-01-01'},{'purpose':'unknown'},{'timing':'unknown'}):
            self.assertEqual(self.register(**changes).status_code,400)
        self.assertFalse(ExtraordinaryCharge.objects.exists())

    def test_idempotent_replay_and_changed_retry_do_not_duplicate_or_modify_amount(self):
        request=str(uuid4());self.register(request_id=request)
        self.assertEqual(self.register(request_id=request).status_code,200)
        self.assertEqual(self.register(request_id=request,amount=15000).status_code,409)
        self.assertEqual(ExtraordinaryCharge.objects.get().amount,12000)
        self.assertEqual(ExtraordinaryChargeEvent.objects.count(),1)

    def test_same_concept_or_second_entry_cannot_be_recreated_as_new_request(self):
        self.register()
        self.assertEqual(self.register(concept=' INGRESO   PARCIAL DE NOVIEMBRE ',purpose='other').status_code,409)
        self.assertEqual(self.register(concept='Otra descripción del mismo ingreso').status_code,409)
        self.assertEqual(ExtraordinaryCharge.objects.count(),1)

    def test_legacy_monthly_charge_is_preserved_and_cannot_be_duplicated_as_entry(self):
        self.issue();row=MonthlyCharge.objects.get()
        snapshot={**row.snapshot,'amount':11000,'covered_days':11,'version':1,'rounding':'ROUND_HALF_UP'}
        MonthlyCharge.objects.filter(pk=row.pk).update(amount=11000,covered_days=11,snapshot=snapshot)
        self.assertEqual(self.register().status_code,409)
        self.assertEqual(self.register(purpose='other',concept='Torneo autorizado',amount=5000).status_code,201)
        row.refresh_from_db();self.assertEqual((row.amount,row.snapshot),(11000,snapshot))
        data=self.client_for(self.root).get('/api/mensualidades/').data['results'][0]
        self.assertEqual(data['calculation_kind'],'legacy_prorated')

    def test_audit_failure_rolls_back_and_no_free_edit_delete_endpoints(self):
        with patch('club.extraordinary_charges.ExtraordinaryChargeEvent.objects.create',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.register()
        self.assertFalse(ExtraordinaryCharge.objects.exists())
        client=self.client_for(self.root)
        self.assertEqual(client.patch('/api/cobros-extraordinarios/',{},format='json').status_code,405)
        self.assertEqual(client.delete('/api/cobros-extraordinarios/').status_code,405)

    def test_database_constraints_reject_invalid_amount_source_and_duplicate_entry(self):
        self.register();row=ExtraordinaryCharge.objects.get()
        for changes in ({'amount':0},{'purpose':'bad'},{'timing':'bad'},{'period':date(2026,11,2)}):
            with self.assertRaises(IntegrityError),transaction.atomic():ExtraordinaryCharge.objects.filter(pk=row.pk).update(**changes)

    def test_ordinary_automation_simulates_by_default_and_repeated_apply_only_fills_missing(self):
        sink=io.StringIO();call_command('emit_monthly_charges',actor=self.root.username,month='2026-11',stdout=sink)
        self.assertEqual(json.loads(sink.getvalue())['mode'],'simulation');self.assertFalse(MonthlyCharge.objects.exists())
        sink=io.StringIO();call_command('emit_monthly_charges',actor=self.root.username,month='2026-11',apply=True,stdout=sink)
        self.assertEqual(json.loads(sink.getvalue())['issued'],1)
        sink=io.StringIO();call_command('emit_monthly_charges',actor=self.root.username,month='2026-11',apply=True,stdout=sink)
        self.assertEqual(json.loads(sink.getvalue())['existing'],1);self.assertEqual(MonthlyCharge.objects.count(),1)


class ExtraordinaryConcurrencyTests(ExtraFixtures,TransactionTestCase):
    def setUp(self):self.prepare()
    def together(self,first,second):
        barrier=Barrier(2)
        def run(fn):
            close_old_connections()
            try:barrier.wait(timeout=10);return fn().status_code
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:return sorted(pool.map(run,(first,second)))

    def test_same_request_race_records_one_charge_and_one_audit(self):
        request=str(uuid4())
        self.assertEqual(self.together(lambda:self.register(request_id=request),lambda:self.register(request_id=request)),[200,201])
        self.assertEqual((ExtraordinaryCharge.objects.count(),ExtraordinaryChargeEvent.objects.count()),(1,1))

    def test_concurrent_new_requests_cannot_duplicate_same_entry_or_concept(self):
        self.assertEqual(self.together(lambda:self.register(),lambda:self.register()),[201,409])
        self.assertEqual(ExtraordinaryCharge.objects.count(),1)


class EntrySuggestionTests(ExtraFixtures,TestCase):
    def setUp(self):
        self.prepare()
        entry=datetime(2026,11,16,12,tzinfo=club_timezone())
        Enrollment.objects.filter(pk=self.enrollment.pk).update(starts_at=entry)
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=entry)
        self.path=f'/api/alumnas/{self.student.pk}/cobros-extraordinarios/sugerencia/'

    def suggestion(self,person=None,period='2026-11'):
        return self.client_for(person or self.root).get(self.path,{'period':period})

    def test_suggested_proportional_is_optional_and_actual_manual_amount_can_differ(self):
        response=self.suggestion();self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['amount'],15000);self.assertFalse(response.data['is_binding'])
        self.assertEqual((response.data['covered_days'],response.data['days_in_month']),(15,30))
        self.assertFalse(ExtraordinaryCharge.objects.exists());self.assertFalse(MonthlyCharge.objects.exists())
        self.assertEqual(self.register(amount=12000).status_code,201)
        self.assertEqual(ExtraordinaryCharge.objects.get().amount,12000)

    def test_only_active_superadmin_can_consult_suggestion(self):
        for person in (self.teacher,self.guardian):self.assertEqual(self.suggestion(person).status_code,403)
        self.assertEqual(self.suggestion()['Cache-Control'],'no-store')

    def test_missing_historical_group_uses_labeled_current_group_reference_without_changing_history(self):
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=datetime(2026,11,18,tzinfo=club_timezone()))
        before=list(StudentGroupPeriod.objects.filter(student=self.student).values())
        result=self.suggestion().data
        self.assertEqual(result['amount'],15000)
        self.assertEqual(result['basis'],'current_group_reference')
        self.assertIn('historial de ingreso incompleto',result['basis_label'])
        self.assertFalse(MonthlyCharge.objects.exists())
        self.assertEqual(list(StudentGroupPeriod.objects.filter(student=self.student).values()),before)
        self.assertEqual(self.register(amount=12999).status_code,201)

    def test_missing_group_tariff_names_the_group_instead_of_requiring_individual_exceptions(self):
        MonthlyTariff.objects.filter(group=self.a).update(month=date(2026,10,1))
        result=self.suggestion().data
        self.assertIsNone(result['amount']);self.assertIn(self.a.name,result['message'])
        self.assertIn('no hace falta una excepción individual',result['message'])

    def test_known_group_at_entry_has_priority_over_current_group_for_reference(self):
        self.student.current_group=self.b;self.student.save(update_fields=['current_group'])
        self.configure(target_id=self.b.pk,amount=45000)
        result=self.suggestion().data
        self.assertEqual(result['amount'],15000);self.assertEqual(result['basis'],'historical_group')
        self.assertIn(self.a.name,result['basis_label'])

    def test_individual_tariff_takes_priority_and_zero_reference_does_not_create_charge(self):
        self.individual(amount=24000)
        self.assertEqual(self.suggestion().data['amount'],12000)
        self.assertEqual(self.suggestion().data['source'],'student')
        self.individual(amount=0,revision=1)
        self.assertEqual(self.suggestion().data['amount'],0)
        self.assertFalse(ExtraordinaryCharge.objects.exists())

    def test_rounding_is_reference_only_and_leap_month_uses_actual_calendar(self):
        self.configure(revision=1,amount=3)
        self.assertEqual(self.suggestion().data['amount'],2)
        entered=datetime(2024,2,15,12,tzinfo=club_timezone())
        Enrollment.objects.filter(pk=self.enrollment.pk).update(starts_at=entered)
        StudentGroupPeriod.objects.filter(student=self.student).update(starts_at=entered)
        self.configure(month='2024-02',amount=1000)
        result=self.suggestion(period='2024-02').data
        self.assertEqual((result['amount'],result['days_in_month']),(517,29))

    def test_existing_entry_is_not_recommended_again_and_get_never_changes_its_amount(self):
        self.register(amount=12000)
        self.assertIsNone(self.suggestion().data['amount'])
        self.assertEqual(ExtraordinaryCharge.objects.get().amount,12000)
