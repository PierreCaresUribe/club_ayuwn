from datetime import date,timedelta
from unittest.mock import patch
from django.test import TestCase,override_settings
from .models import ExtraordinaryCharge,MonthlyCharge
from .tests_extraordinary_charges import ExtraFixtures


class GuardianStatementTests(ExtraFixtures,TestCase):
    def setUp(self):
        self.prepare()
        self.link.can_pay=True;self.link.can_view=False;self.link.starts_at=self.now-timedelta(days=1)
        self.link.save(update_fields=['can_pay','can_view','starts_at'])
        clock=patch('club.guardian_statement.statement_now',side_effect=lambda:self.now+timedelta(days=1))
        clock.start();self.addCleanup(clock.stop)

    def statement(self,person=None,**query):return self.client_for(person or self.guardian).get('/api/mensualidades/',query)

    def test_checkout_button_is_gated_by_sandbox_flag_and_excludes_future_and_zero(self):
        self.issue();self.register(purpose='other',concept='Actual',amount=5000)
        self.register(purpose='other',concept='Futuro',amount=12000,timing='next_month')
        with override_settings(FLOW_ENABLED=False):
            self.assertFalse(any(row['can_pay_online'] for row in self.statement().data['results']))
        with override_settings(FLOW_ENABLED=True,FLOW_ENVIRONMENT='sandbox'):
            rows=self.statement().data['results']
            self.assertEqual(sum(row['can_pay_online'] for row in rows),2)
            self.assertFalse(next(row for row in rows if row['concept']=='Futuro')['can_pay_online'])
        with override_settings(FLOW_ENABLED=True,FLOW_ENVIRONMENT='production'):
            self.assertFalse(any(row['can_pay_online'] for row in self.statement().data['results']))
        MonthlyCharge.objects.filter(student=self.student).update(amount=0,base_amount=0)
        with override_settings(FLOW_ENABLED=True,FLOW_ENVIRONMENT='sandbox'):
            self.assertFalse(next(row for row in self.statement().data['results'] if row['kind']=='monthly')['can_pay_online'])

    def test_checkout_visibility_does_not_restore_revoked_faculty(self):
        self.issue()
        self.link.can_pay=False;self.link.save(update_fields=['can_pay'])
        with override_settings(FLOW_ENABLED=True,FLOW_ENVIRONMENT='sandbox'):
            self.assertEqual(self.statement().data['results'],[])

    def test_combines_monthly_and_extraordinary_without_merging_concepts_or_private_reasons(self):
        self.issue()
        self.register(purpose='other',concept='Torneo de noviembre',amount=5000)
        self.register(purpose='other',concept='Torneo de diciembre',amount=12000,timing='next_month')
        response=self.statement();self.assertEqual(response.status_code,200)
        data=response.data;self.assertTrue(data['consolidated']);self.assertFalse(data['can_issue'])
        self.assertEqual(data['count'],3);self.assertEqual({row['kind'] for row in data['results']},{'monthly','extraordinary'})
        self.assertEqual(data['summary'],{'payable_amount':35000,'overdue_amount':5000,'scheduled_amount':12000})
        self.assertEqual(data['results'][0]['concept'],'Torneo de noviembre')
        for row in data['results']:
            self.assertNotIn('reason',row);self.assertNotIn('snapshot',row);self.assertNotIn('issued_by',row)
        self.assertNotIn('Monto autorizado para demostración',str(data));self.assertEqual(response['Cache-Control'],'no-store')

    def test_current_financial_faculty_is_required_for_both_rows_and_summary(self):
        self.issue();self.register(purpose='other')
        self.assertEqual(self.statement().data['count'],2)
        self.link.can_pay=False;self.link.save(update_fields=['can_pay'])
        data=self.statement().data
        self.assertEqual(data['count'],0);self.assertEqual(data['results'],[])
        self.assertEqual(data['summary'],{'payable_amount':0,'overdue_amount':0,'scheduled_amount':0})
        self.link.can_pay=True;self.link.revoked_at=self.now;self.link.save(update_fields=['can_pay','revoked_at'])
        self.assertEqual(self.statement().data['count'],0)

    def test_alien_pupil_filter_and_teacher_do_not_reveal_rows_or_totals(self):
        self.issue();self.register(purpose='other')
        self.assertEqual(self.statement(self.other,student_id=self.student.pk).status_code,404)
        self.assertEqual(self.statement(self.teacher).status_code,403)
        self.assertEqual(self.statement(self.other).data['summary']['payable_amount'],0)

    def test_summary_covers_all_filtered_pages_and_scheduled_money_is_not_current_debt(self):
        for index in range(21):self.register(purpose='other',concept=f'Concepto ficticio {index}',amount=100)
        first=self.statement().data;second=self.statement(page=2).data
        self.assertEqual(first['count'],21);self.assertEqual(len(first['results']),20);self.assertEqual(len(second['results']),1)
        self.assertEqual(first['summary'],second['summary']);self.assertEqual(first['summary']['payable_amount'],2100)
        self.assertEqual(self.statement(page=3).status_code,404)

    def test_month_filter_uses_collection_month_and_search_scopes_summary(self):
        self.issue();self.register(purpose='other',concept='Inscripción próxima',amount=5000,timing='next_month')
        november=self.statement(month='2026-11').data;december=self.statement(month='2026-12').data
        self.assertEqual(november['count'],1);self.assertEqual(november['summary']['payable_amount'],30000)
        self.assertEqual(december['count'],1);self.assertEqual(december['results'][0]['period'],'2026-11')
        self.assertEqual(december['results'][0]['month'],'2026-12')
        self.assertEqual(december['summary'],{'payable_amount':0,'overdue_amount':0,'scheduled_amount':5000})
        self.assertEqual(self.statement(search='No coincide').data['summary']['scheduled_amount'],0)

    def test_scholarship_remains_visible_but_is_not_added_to_pending_total(self):
        self.individual(amount=0);self.issue();data=self.statement().data
        self.assertEqual(data['count'],1);self.assertEqual(data['summary']['payable_amount'],0)
        self.assertEqual(data['results'][0]['status_name'],'Beca completa');self.assertFalse(data['results'][0]['payable'])
