from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.db import close_old_connections, connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .activation_limit import consume_activation_request
from .activation_service import issue_activation_code
from .models import AccountActivation, ActivationRequestLimit, AuthSession, User, UserRole
from .tests_activation_service import ActivationFixtures, PASSWORD_A


@override_settings(ACCOUNT_ACTIVATION_REQUEST_LIMIT=10)
class ActivationApiTests(ActivationFixtures, TestCase):
    url = "/api/auth/activate/"

    def setUp(self):
        self.create_people()
        self.issued = self.issue()
        self.client = APIClient()
        self.data = {"username": self.recipient.username, "code": self.issued.code, "new_password": PASSWORD_A}

    def post(self, **changes):
        return self.client.post(self.url, {**self.data, **changes}, format="json")

    def test_activation_then_login_without_auto_session_or_privilege_change(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["Pragma"], "no-cache")
        self.assertNotIn("access", response.data)
        self.assertFalse(AuthSession.objects.exists())
        self.recipient.refresh_from_db()
        self.assertTrue(self.recipient.is_active)
        self.assertTrue(self.recipient.check_password(PASSWORD_A))
        self.assertEqual(self.recipient.role, UserRole.GUARDIAN)
        self.assertFalse(self.recipient.is_staff or self.recipient.is_superuser)
        login = self.client.post("/api/auth/login/", {"username": self.recipient.username, "password": PASSWORD_A}, format="json")
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.data["access"])

    def test_unknown_wrong_expired_and_reused_share_generic_response(self):
        wrong = self.post(code="AAAA-BBBB-CCCC")
        unknown = self.post(username="persona.inexistente")
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(unknown.data, wrong.data)
        now = timezone.now()
        with patch("accounts.activation_service.timezone.now", return_value=self.issued.expires_at):
            expired = self.post()
        self.assertEqual(expired.data, wrong.data)
        reissued = self.issue()
        self.assertEqual(self.post(code=reissued.code).status_code, 200)
        self.assertEqual(self.post(code=reissued.code).data, wrong.data)
        self.assertGreaterEqual(now, AccountActivation.objects.get(pk=self.issued.id).created_at)

    def test_password_rejected_without_consuming_invitation(self):
        response = self.post(new_password="123456789012345")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.data["new_password"])
        self.assertNotIn(self.issued.code, str(response.data))
        activation = AccountActivation.objects.get(pk=self.issued.id)
        self.assertIsNone(activation.consumed_at)
        self.assertEqual(activation.failed_attempts, 0)
        self.assertEqual(self.post().status_code, 200)

    def test_five_wrong_codes_revokes_invitation(self):
        for _ in range(5):
            self.assertEqual(self.post(code="AAAA-BBBB-CCCC").status_code, 400)
        activation = AccountActivation.objects.get(pk=self.issued.id)
        self.assertEqual(activation.failed_attempts, 5)
        self.assertIsNotNone(activation.revoked_at)
        self.assertEqual(self.post().status_code, 400)
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_active)

    def test_input_cannot_set_roles_dates_or_use_overlong_password(self):
        for extra in ({"role": "super_admin"}, {"is_active": True}, {"expires_at": "2099-01-01"}, {"new_password": "X" * 73}):
            with self.subTest(extra=extra):
                self.assertEqual(self.post(**extra).status_code, 400)
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_active)
        self.assertEqual(AccountActivation.objects.get(pk=self.issued.id).failed_attempts, 0)

    @override_settings(ACCOUNT_ACTIVATION_REQUEST_LIMIT=2)
    def test_limit_counts_unknown_users_malformed_json_and_ignores_forwarded_ip(self):
        first = self.client.post(self.url, "{", content_type="application/json")
        self.assertEqual(first.status_code, 400)
        self.assertEqual(self.post(username="nadie").status_code, 400)
        response = self.client.post(self.url, self.data, format="json", HTTP_X_FORWARDED_FOR="192.0.2.44")
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response["Retry-After"]), 0)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(ActivationRequestLimit.objects.count(), 1)
        self.assertNotIn("127.0.0.1", ActivationRequestLimit.objects.get().key)
        self.assertEqual(AccountActivation.objects.get(pk=self.issued.id).failed_attempts, 0)

    def test_bearer_header_does_not_bypass_or_require_authentication(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer invalid")
        self.assertEqual(self.post().status_code, 200)

    def test_only_json_is_accepted(self):
        response = self.client.post(self.url, self.data, format="multipart")
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_no_side_effects_with_get(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_active)


class ActivationLimitTests(TestCase):
    @override_settings(ACCOUNT_ACTIVATION_REQUEST_LIMIT=1)
    def test_exact_window_boundary_resets_using_server_clock(self):
        now = timezone.now()
        with patch("accounts.activation_limit.timezone.now", return_value=now):
            self.assertEqual(consume_activation_request("192.0.2.1"), 0)
            self.assertEqual(consume_activation_request("192.0.2.1"), 900)
        with patch("accounts.activation_limit.timezone.now", return_value=now + timedelta(minutes=15)):
            self.assertEqual(consume_activation_request("192.0.2.1"), 0)
        self.assertEqual(ActivationRequestLimit.objects.get().requests, 1)

    def test_normalizes_ipv6_and_keeps_ips_independent(self):
        consume_activation_request("2001:0db8::1")
        consume_activation_request("2001:db8::1")
        consume_activation_request("192.0.2.2")
        self.assertEqual(sorted(ActivationRequestLimit.objects.values_list("requests", flat=True)), [1, 2])

    def test_old_counters_are_removed_on_traffic(self):
        old = ActivationRequestLimit.objects.create(key="a" * 64, window_start=timezone.now() - timedelta(days=2))
        consume_activation_request("192.0.2.2")
        self.assertFalse(ActivationRequestLimit.objects.filter(pk=old.pk).exists())


@override_settings(ACCOUNT_ACTIVATION_REQUEST_LIMIT=1)
class ActivationLimitConcurrencyTests(TransactionTestCase):
    def test_first_requests_from_two_connections_only_admit_one(self):
        barrier = Barrier(2)

        def attempt():
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    pid = cursor.fetchone()[0]
                barrier.wait(timeout=10)
                return pid, consume_activation_request("192.0.2.9")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(len({pid for pid, _ in results}), 2)
        self.assertEqual(sum(wait == 0 for _, wait in results), 1)
        self.assertEqual(ActivationRequestLimit.objects.get().requests, 1)
