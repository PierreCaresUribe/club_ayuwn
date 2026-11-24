import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone as utc_timezone
from threading import Barrier
from unittest.mock import patch

from django.core.management import call_command
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from .models import Enrollment, ExtraordinaryCharge, MonthlyCharge, MonthlyChargeEvent, MonthlyTariff
from .monthly_job import JOB_PATH, signature
from .tests_monthly_charges import ChargeFixtures

TEST_KEY = 'independent-job-test-key-which-is-at-least-32-bytes'


class JobFixtures(ChargeFixtures):
    def setUp(self):
        self.prepare()
        config = override_settings(MONTHLY_JOB_SECRET=TEST_KEY, MONTHLY_JOB_ENABLED=True,
            MONTHLY_JOB_ACTOR=self.root.username, MONTHLY_JOB_START_MONTH='2026-11', MONTHLY_JOB_DUE_DAY='5')
        config.enable()
        self.addCleanup(config.disable)

    def job(self, mode='simulation', *, data=None, timestamp=None, key=TEST_KEY, secure=True, path=JOB_PATH):
        body = json.dumps(data if data is not None else {'mode': mode}).encode()
        timestamp = timestamp or str(int(time.time()))
        return APIClient().post(path, body, content_type='application/json', secure=secure,
            HTTP_X_CLUB_TIMESTAMP=timestamp, HTTP_X_CLUB_SIGNATURE=signature(key, timestamp, body))


class MonthlyJobTests(JobFixtures, TestCase):
    def test_simulation_reports_counts_without_writing_debts_or_exposing_people(self):
        response = self.job()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['mode'], 'simulation')
        self.assertEqual(response.data['month'], '2026-11')
        self.assertGreater(response.data['eligible'], 0)
        self.assertEqual(response.data['issued'], 0)
        self.assertFalse(MonthlyCharge.objects.exists())
        self.assertFalse(MonthlyChargeEvent.objects.exists())
        self.assertNotIn(self.student.display_name, str(response.data))
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_apply_is_disabled_until_explicitly_enabled_but_simulation_still_works(self):
        with override_settings(MONTHLY_JOB_ENABLED=False):
            self.assertEqual(self.job('apply').status_code, 503)
            self.assertEqual(self.job().status_code, 200)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_apply_replay_preserves_debts_due_dates_and_scheduled_audit_origin(self):
        first = self.job('apply')
        self.assertEqual(first.status_code, 200)
        before = list(MonthlyCharge.objects.values())
        self.assertGreater(len(before), 0)
        row = MonthlyCharge.objects.get(student=self.student)
        self.assertEqual((row.amount, row.due_date), (30000, date(2026,11,27)))
        self.assertEqual(row.snapshot['issuance_origin'], 'scheduled')
        self.assertEqual(row.issued_by, self.root)
        self.assertEqual(MonthlyChargeEvent.objects.get(charge=row).actor, self.root)
        second = self.job('apply')
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data['issued'], 0)
        self.assertEqual(list(MonthlyCharge.objects.values()), before)
        self.assertFalse(ExtraordinaryCharge.objects.exists())

    def test_no_key_or_user_login_can_invoke_the_job(self):
        for person in (self.root, self.teacher, self.guardian):
            response = self.client_for(person).post(JOB_PATH, {'mode':'apply'}, format='json', secure=True)
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.job(key='different-key-at-least-thirty-two-bytes').status_code, 403)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_old_future_or_modified_signed_requests_are_rejected(self):
        for delta in (-301, 301):
            self.assertEqual(self.job(timestamp=str(int(time.time()) + delta)).status_code, 403)
        timestamp = str(int(time.time()))
        response = APIClient().post(JOB_PATH, b'{"mode":"apply"}', content_type='application/json', secure=True,
            HTTP_X_CLUB_TIMESTAMP=timestamp,
            HTTP_X_CLUB_SIGNATURE=signature(TEST_KEY, timestamp, b'{"mode":"simulation"}'))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_arbitrary_month_actor_due_day_and_query_are_not_capabilities(self):
        for extra in ({'month':'2020-01'}, {'actor':'otra'}, {'due_day':1}, {'mode':'delete'}):
            self.assertEqual(self.job(data={'mode':'apply', **extra}).status_code, 400)
        self.assertEqual(self.job(path=JOB_PATH+'?month=2020-01').status_code, 400)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_requires_https_and_independent_nonempty_secret(self):
        self.assertEqual(self.job(secure=False).status_code, 403)
        from django.conf import settings
        for key in ('', 'short', settings.SECRET_KEY, settings.JWT_SIGNING_KEY):
            with override_settings(MONTHLY_JOB_SECRET=key):
                self.assertEqual(self.job().status_code, 503)

    def test_missing_future_or_bad_policy_fails_closed(self):
        for config in ({'MONTHLY_JOB_START_MONTH':''}, {'MONTHLY_JOB_START_MONTH':'2026-12'},
                       {'MONTHLY_JOB_DUE_DAY':'0'}, {'MONTHLY_JOB_DUE_DAY':'32'},
                       {'MONTHLY_JOB_ACTOR':'missing'}):
            with override_settings(**config):
                self.assertEqual(self.job('apply').status_code, 503)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_deactivated_or_non_admin_responsible_cannot_issue(self):
        User.objects.filter(pk=self.root.pk).update(is_active=False)
        self.assertEqual(self.job('apply').status_code, 503)
        User.objects.filter(pk=self.root.pk).update(is_active=True, role=self.teacher.role)
        self.assertEqual(self.job('apply').status_code, 503)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_missing_tariff_partial_entry_and_existing_charges_are_never_invented(self):
        MonthlyTariff.objects.all().update(month=date(2026,10,1))
        result = self.job('apply')
        self.assertEqual(result.data['issued'], 0)
        self.assertGreater(result.data['review'], 0)
        MonthlyTariff.objects.all().update(month=date(2026,11,1))
        Enrollment.objects.filter(student=self.student).update(starts_at=self.now)
        result = self.job('apply')
        self.assertEqual(result.status_code, 200)
        self.assertFalse(MonthlyCharge.objects.filter(student=self.student).exists())
        self.assertFalse(ExtraordinaryCharge.objects.exists())

    def test_zero_scholarship_is_preserved_and_command_shares_idempotence(self):
        self.individual(amount=0)
        output = io.StringIO()
        call_command('emit_monthly_charges', actor=self.root.username, month='2026-11', stdout=output)
        self.assertEqual(json.loads(output.getvalue())['issued'], 0)
        self.job('apply')
        row = MonthlyCharge.objects.get(student=self.student)
        self.assertEqual((row.amount, row.base_amount), (0, 0))
        output = io.StringIO()
        call_command('emit_monthly_charges', actor=self.root.username, month='2026-11', apply=True, stdout=output)
        self.assertEqual(json.loads(output.getvalue())['issued'], 0)

    def test_current_month_is_server_santiago_month_not_utc_or_client_selection(self):
        self.now = datetime(2026,12,1,1,0,tzinfo=utc_timezone.utc)
        self.assertEqual(self.job().data['month'], '2026-11')
        self.now = datetime(2026,12,1,4,0,tzinfo=utc_timezone.utc)
        result = self.job('apply')
        self.assertEqual(result.data['month'], '2026-12')
        self.assertEqual(result.data['issued'], 0)
        self.assertGreater(result.data['review'], 0)
        self.assertFalse(MonthlyCharge.objects.exists())

    def test_unexpected_failure_rolls_back_batch_before_retry(self):
        from .monthly_batch import issue_charge
        def fail_after_write(*args, **kwargs):
            issue_charge(*args, **kwargs)
            raise RuntimeError('Controlled test failure')
        with patch('club.monthly_batch.issue_charge', side_effect=fail_after_write):
            with self.assertRaises(RuntimeError):
                self.job('apply')
        self.assertFalse(MonthlyCharge.objects.exists())
        self.assertFalse(MonthlyChargeEvent.objects.exists())
        self.assertEqual(self.job('apply').status_code, 200)


class MonthlyJobConcurrencyTests(JobFixtures, TransactionTestCase):
    def test_parallel_runs_never_duplicate_student_month_or_audit(self):
        barrier = Barrier(2)
        def run():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.job('apply').status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: run(), range(2)))
        self.assertIn(200, results)
        self.assertTrue(all(code in (200,409) for code in results))
        self.assertEqual(MonthlyCharge.objects.filter(student=self.student).count(), 1)
        self.assertEqual(MonthlyChargeEvent.objects.count(), MonthlyCharge.objects.count())
