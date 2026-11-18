"""Datos sintéticos; concurrencia con conexiones reales y bloqueos observados."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from queue import Queue
from threading import Barrier
import time
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from .activation_service import ActivationStatus, activate_account, issue_activation_code
from .models import AccountAccessChange, AccountActivation, AuthSession, User, UserRole
from .views import LoginView, LogoutView


PASSWORD_A = "piedras nubes reman por el lago"
PASSWORD_B = "nubes ámbar reman sobre lagos verdes"


class ActivationFixtures:
    def create_people(self):
        self.admin = User.objects.create_user(
            username="elena.vega", first_name="Elena", last_name="Vega",
            role=UserRole.SUPER_ADMIN,
        )
        self.recipient = User.objects.create_user(
            username="rocio.mella", first_name="Rocío", last_name="Mella",
            role=UserRole.GUARDIAN, is_active=False,
        )

    def issue(self):
        return issue_activation_code(actor_id=self.admin.pk, user_id=self.recipient.pk)

    def activate(self, code, password=PASSWORD_A, username=None):
        return activate_account(
            username=username or self.recipient.username, code=code, new_password=password,
        )


@override_settings(ACCOUNT_ACTIVATION_MAX_ATTEMPTS=5)
class ActivationServiceTests(ActivationFixtures, TestCase):
    def setUp(self):
        self.create_people()

    def test_issuance_hides_secret_in_repr_and_stores_only_argon2id(self):
        issued = self.issue()
        activation = AccountActivation.objects.get(pk=issued.id)
        self.assertNotIn(issued.code, repr(issued))
        self.assertNotIn(issued.code, activation.code_hash)
        self.assertTrue(activation.code_hash.startswith("argon2$argon2id$"))
        self.assertEqual(activation.issued_by_id, self.admin.pk)
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_active)
        self.assertFalse(self.recipient.has_usable_password())

    def test_issuer_permission_and_active_state_checked_from_database(self):
        for changes in ({"role": UserRole.TEACHER}, {"is_active": False}):
            with self.subTest(changes=changes):
                User.objects.filter(pk=self.admin.pk).update(**changes)
                with self.assertRaises(PermissionDenied):
                    self.issue()
                User.objects.filter(pk=self.admin.pk).update(role=UserRole.SUPER_ADMIN, is_active=True)
        self.assertFalse(AccountActivation.objects.exists())

    def test_issuance_rejects_active_disabled_legacy_and_privileged_accounts(self):
        for changes in (
            {"is_active": True}, {"role": UserRole.SUPER_ADMIN},
            {"role": ""}, {"is_staff": True}, {"is_superuser": True},
            {"password": "argon2$legacy-synthetic-password"},
        ):
            with self.subTest(changes=changes):
                User.objects.filter(pk=self.recipient.pk).update(**changes)
                with self.assertRaises(PermissionDenied):
                    self.issue()
                self.recipient.set_unusable_password()
                User.objects.filter(pk=self.recipient.pk).update(
                    is_active=False, role=UserRole.GUARDIAN, is_staff=False,
                    is_superuser=False, password=self.recipient.password,
                )
        self.assertFalse(AccountActivation.objects.exists())

    def test_reissue_revokes_previous_code_and_keeps_history(self):
        first, second = self.issue(), self.issue()
        old = AccountActivation.objects.get(pk=first.id)
        self.assertIsNotNone(old.revoked_at)
        self.assertEqual(self.activate(first.code).status, ActivationStatus.INVALID)
        self.assertEqual(self.activate(second.code).status, ActivationStatus.ACTIVATED)
        self.assertEqual(AccountActivation.objects.count(), 2)

    def test_failed_reissue_rolls_back_revocation(self):
        first = self.issue()
        with patch.object(AccountActivation.objects, "create", side_effect=IntegrityError("synthetic failure")):
            with self.assertRaises(IntegrityError):
                self.issue()
        activation = AccountActivation.objects.get(pk=first.id)
        self.assertIsNone(activation.revoked_at)
        self.assertEqual(self.activate(first.code).status, ActivationStatus.ACTIVATED)

    def test_success_sets_private_password_and_preserves_role_and_flags(self):
        issued = self.issue()
        previous_session = AuthSession.objects.create(
            user=self.recipient, expires_at=timezone.now() + timedelta(minutes=5),
        )
        result = self.activate(issued.code, username=" ROCIO.MELLA ")
        self.assertEqual(result.status, ActivationStatus.ACTIVATED)
        self.recipient.refresh_from_db()
        activation = AccountActivation.objects.get(pk=issued.id)
        self.assertTrue(self.recipient.check_password(PASSWORD_A))
        self.assertTrue(self.recipient.password.startswith("argon2$argon2id$"))
        self.assertTrue(self.recipient.is_active)
        self.assertEqual(self.recipient.role, UserRole.GUARDIAN)
        self.assertFalse(self.recipient.is_staff)
        self.assertFalse(self.recipient.is_superuser)
        self.assertIsNotNone(activation.consumed_at)
        previous_session.refresh_from_db()
        self.assertIsNotNone(previous_session.revoked_at)
        self.assertEqual(AuthSession.objects.count(), 1)
        event = AccountAccessChange.objects.get(target=self.recipient)
        self.assertEqual(event.actor_id, self.recipient.pk)
        self.assertFalse(event.previous_active)
        self.assertTrue(event.new_active)

    def test_teacher_first_activation_is_supported(self):
        User.objects.filter(pk=self.recipient.pk).update(role=UserRole.TEACHER)
        issued = self.issue()
        self.assertEqual(self.activate(issued.code).status, ActivationStatus.ACTIVATED)
        self.recipient.refresh_from_db()
        self.assertEqual(self.recipient.role, UserRole.TEACHER)

    def test_account_state_is_rechecked_after_code_was_issued(self):
        issued = self.issue()
        for changes in (
            {"is_active": True}, {"role": UserRole.SUPER_ADMIN},
            {"role": ""}, {"is_staff": True}, {"is_superuser": True},
            {"password": "argon2$legacy-synthetic-password"},
        ):
            with self.subTest(changes=changes):
                User.objects.filter(pk=self.recipient.pk).update(**changes)
                self.assertEqual(self.activate(issued.code).status, ActivationStatus.INVALID)
                self.recipient.set_unusable_password()
                User.objects.filter(pk=self.recipient.pk).update(
                    is_active=False, role=UserRole.GUARDIAN, is_staff=False,
                    is_superuser=False, password=self.recipient.password,
                )
        activation = AccountActivation.objects.get(pk=issued.id)
        self.assertIsNone(activation.consumed_at)
        self.assertEqual(activation.failed_attempts, 0)

    def test_login_requires_activation_and_logout_revokes_resulting_session(self):
        issued = self.issue()
        factory = APIRequestFactory()

        def login():
            return LoginView.as_view()(factory.post(
                "/api/auth/login/", {"username": self.recipient.username, "password": PASSWORD_A},
                format="json", REMOTE_ADDR="127.0.0.1",
            ))

        self.assertEqual(login().status_code, 401)
        self.assertEqual(self.activate(issued.code).status, ActivationStatus.ACTIVATED)
        response = login()
        self.assertEqual(response.status_code, 200)
        authorization = "Bearer " + response.data["access"]
        statuses = [LogoutView.as_view()(factory.post(
            "/api/auth/logout/", {}, format="json", HTTP_AUTHORIZATION=authorization,
            REMOTE_ADDR="127.0.0.1",
        )).status_code for _ in range(2)]
        self.assertEqual(statuses, [204, 401])

    def test_used_code_cannot_change_password_again(self):
        issued = self.issue()
        self.activate(issued.code)
        self.assertEqual(self.activate(issued.code, PASSWORD_B).status, ActivationStatus.INVALID)
        self.recipient.refresh_from_db()
        self.assertTrue(self.recipient.check_password(PASSWORD_A))
        self.assertEqual(AccountAccessChange.objects.count(), 1)

    def test_previous_activation_cannot_be_reused_as_password_recovery(self):
        issued = self.issue()
        self.activate(issued.code)
        self.recipient.refresh_from_db()
        self.recipient.set_unusable_password()
        self.recipient.is_active = False
        self.recipient.save(update_fields=["password", "is_active"])
        with self.assertRaises(PermissionDenied):
            self.issue()
        self.assertEqual(self.activate(issued.code, PASSWORD_B).status, ActivationStatus.INVALID)
        self.assertEqual(AccountActivation.objects.count(), 1)

    def test_unknown_user_missing_code_and_wrong_user_are_generic(self):
        issued = self.issue()
        for username in ("no.existe", "elena.vega", "", "x" * 151):
            with self.subTest(username=username):
                result = activate_account(username=username, code=issued.code, new_password=PASSWORD_A)
                self.assertEqual(result.status, ActivationStatus.INVALID)
                self.assertFalse(result.password_errors)
        other = User.objects.create_user(username="ines.salas", role=UserRole.TEACHER, is_active=False)
        self.assertEqual(self.activate(issued.code, username=other.username).status, ActivationStatus.INVALID)
        self.assertFalse(AccountActivation.objects.get(pk=issued.id).consumed_at)

    def test_wrong_code_is_bound_to_its_account(self):
        issued = self.issue()
        other = User.objects.create_user(username="ines.salas", role=UserRole.TEACHER, is_active=False)
        other_code = issue_activation_code(actor_id=self.admin.pk, user_id=other.pk)
        self.assertEqual(self.activate(other_code.code).status, ActivationStatus.INVALID)
        self.assertEqual(AccountActivation.objects.get(pk=issued.id).failed_attempts, 1)
        self.assertEqual(self.activate(issued.code).status, ActivationStatus.ACTIVATED)

    def test_wrong_and_malformed_codes_increment_and_exhaust_limit(self):
        issued = self.issue()
        for wrong in ("AAAA-AAAA-AAAA", "", None, "?" * 100, "BBBB-BBBB-BBBB"):
            self.assertEqual(self.activate(wrong).status, ActivationStatus.INVALID)
        activation = AccountActivation.objects.get(pk=issued.id)
        self.assertEqual(activation.failed_attempts, 5)
        self.assertIsNotNone(activation.revoked_at)
        self.assertEqual(self.activate(issued.code).status, ActivationStatus.INVALID)
        activation.refresh_from_db()
        self.assertEqual(activation.failed_attempts, 5)
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_active)

    def test_expired_code_is_rejected_and_closed(self):
        issued = self.issue()
        activation = AccountActivation.objects.get(pk=issued.id)
        with patch("accounts.activation_service.timezone.now", return_value=activation.expires_at):
            self.assertEqual(self.activate(issued.code).status, ActivationStatus.INVALID)
        activation.refresh_from_db()
        self.assertIsNotNone(activation.revoked_at)
        self.assertEqual(activation.failed_attempts, 0)

    def test_bad_password_does_not_consume_valid_code_or_echo_password(self):
        issued = self.issue()
        for bad_password in ("Rocio2026!!!!!!", "q" * 73, None):
            result = self.activate(issued.code, bad_password)
            self.assertEqual(result.status, ActivationStatus.PASSWORD_REJECTED)
            self.assertTrue(result.password_errors)
            if bad_password:
                self.assertNotIn(bad_password, str(result))
        activation = AccountActivation.objects.get(pk=issued.id)
        self.assertIsNone(activation.consumed_at)
        self.assertEqual(activation.failed_attempts, 0)
        self.assertEqual(self.activate(issued.code).status, ActivationStatus.ACTIVATED)

    def test_clock_is_checked_again_after_password_hashing(self):
        issued = self.issue()
        activation = AccountActivation.objects.get(pk=issued.id)
        original_set_password = User.set_password
        with patch("accounts.activation_service.timezone.now", return_value=timezone.now()) as clock:
            def cross_expiry(user, password):
                original_set_password(user, password)
                clock.return_value = activation.expires_at
            with patch.object(User, "set_password", autospec=True, side_effect=cross_expiry):
                self.assertEqual(self.activate(issued.code).status, ActivationStatus.INVALID)
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_active)
        self.assertFalse(self.recipient.has_usable_password())

    def test_failure_after_password_write_rolls_back_everything(self):
        issued = self.issue()
        session = AuthSession.objects.create(
            user=self.recipient, expires_at=timezone.now() + timedelta(minutes=5),
        )
        with patch.object(AccountAccessChange.objects, "create", side_effect=RuntimeError("synthetic failure")):
            with self.assertRaises(RuntimeError):
                self.activate(issued.code)
        self.recipient.refresh_from_db()
        session.refresh_from_db()
        self.assertFalse(self.recipient.is_active)
        self.assertFalse(self.recipient.has_usable_password())
        self.assertIsNone(AccountActivation.objects.get(pk=issued.id).consumed_at)
        self.assertIsNone(session.revoked_at)
        self.assertFalse(AccountAccessChange.objects.exists())


@skipUnlessDBFeature("has_select_for_update")
class ActivationConcurrencyTests(ActivationFixtures, TransactionTestCase):
    observed_races = 0

    def setUp(self):
        self.create_people()

    def race(self, operations, *, lock_user_id=None):
        """Ambos backends deben esperar un bloqueo real antes de competir."""
        barrier = Barrier(3)
        backends = Queue()

        def worker(operation):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_id = cursor.fetchone()[0]
                backends.put(backend_id)
                barrier.wait(timeout=5)
                return operation()
            finally:
                connections.close_all()

        pool = ThreadPoolExecutor(max_workers=2)
        try:
            with transaction.atomic():
                locked_id = self.recipient.pk if lock_user_id is None else lock_user_id
                User.objects.select_for_update().get(pk=locked_id)
                futures = [pool.submit(worker, operation) for operation in operations]
                backend_ids = [backends.get(timeout=5), backends.get(timeout=5)]
                self.assertEqual(len(set(backend_ids)), 2)
                barrier.wait(timeout=5)
                deadline = time.monotonic() + 5
                while True:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_stat_clear_snapshot()")
                        cursor.execute(
                            "SELECT count(*) FROM pg_stat_activity WHERE pid = ANY(%s) "
                            "AND wait_event_type = 'Lock'", [backend_ids],
                        )
                        waiting = cursor.fetchone()[0]
                    if waiting == 2:
                        type(self).observed_races += 1
                        break
                    self.assertLess(time.monotonic(), deadline, "No se observaron ambos bloqueos de PostgreSQL")
                    time.sleep(0.02)
            return [future.result(timeout=15) for future in futures]
        finally:
            barrier.abort()
            pool.shutdown(wait=True, cancel_futures=True)

    def test_two_consumers_activate_exactly_once(self):
        issued = self.issue()
        results = self.race([
            lambda: self.activate(issued.code, PASSWORD_A),
            lambda: self.activate(issued.code, PASSWORD_B),
        ])
        self.assertCountEqual([result.status for result in results], [ActivationStatus.ACTIVATED, ActivationStatus.INVALID])
        winner = results.index(next(result for result in results if result.status == ActivationStatus.ACTIVATED))
        self.recipient.refresh_from_db()
        self.assertTrue(self.recipient.check_password([PASSWORD_A, PASSWORD_B][winner]))
        self.assertEqual(AccountAccessChange.objects.filter(target=self.recipient).count(), 1)
        self.assertIsNotNone(AccountActivation.objects.get(pk=issued.id).consumed_at)

    def test_concurrent_failures_do_not_lose_or_exceed_attempts(self):
        issued = self.issue()
        AccountActivation.objects.filter(pk=issued.id).update(failed_attempts=4)
        results = self.race([
            lambda: self.activate("AAAA-AAAA-AAAA"),
            lambda: self.activate("BBBB-BBBB-BBBB"),
        ])
        self.assertTrue(all(result.status == ActivationStatus.INVALID for result in results))
        activation = AccountActivation.objects.get(pk=issued.id)
        self.assertEqual(activation.failed_attempts, 5)
        self.assertIsNotNone(activation.revoked_at)
        self.assertIsNone(activation.consumed_at)
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_active)

    def test_good_code_racing_last_bad_attempt_preserves_consistent_state(self):
        issued = self.issue()
        AccountActivation.objects.filter(pk=issued.id).update(failed_attempts=4)
        results = self.race([
            lambda: self.activate(issued.code),
            lambda: self.activate("AAAA-AAAA-AAAA"),
        ])
        activation = AccountActivation.objects.get(pk=issued.id)
        self.recipient.refresh_from_db()
        if results[0].status == ActivationStatus.ACTIVATED:
            self.assertTrue(self.recipient.is_active)
            self.assertEqual(activation.failed_attempts, 4)
            self.assertIsNotNone(activation.consumed_at)
            self.assertIsNone(activation.revoked_at)
        else:
            self.assertFalse(self.recipient.is_active)
            self.assertEqual(activation.failed_attempts, 5)
            self.assertIsNone(activation.consumed_at)
            self.assertIsNotNone(activation.revoked_at)
        self.assertEqual(results[1].status, ActivationStatus.INVALID)

    def test_two_issuers_leave_only_the_latest_code_open(self):
        issued = self.race([self.issue, self.issue])
        self.assertEqual(AccountActivation.objects.count(), 2)
        current = AccountActivation.objects.get(consumed_at__isnull=True, revoked_at__isnull=True)
        latest = next(item for item in issued if item.id == current.pk)
        self.assertEqual(self.activate(latest.code).status, ActivationStatus.ACTIVATED)

    def test_outer_transaction_is_rejected_before_attempt_can_be_rolled_back(self):
        issued = self.issue()
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.activate("AAAA-AAAA-AAAA")
        self.assertEqual(AccountActivation.objects.get(pk=issued.id).failed_attempts, 0)

    def test_wrong_attempt_persists_on_a_different_connection(self):
        issued = self.issue()
        self.assertEqual(self.activate("AAAA-AAAA-AAAA").status, ActivationStatus.INVALID)
        connection.close()
        self.assertEqual(AccountActivation.objects.get(pk=issued.id).failed_attempts, 1)
