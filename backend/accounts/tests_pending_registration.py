import json
from unittest.mock import patch
from uuid import UUID, uuid4

from django.utils import timezone
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from rest_framework.test import APIClient, APIRequestFactory

from .activation_service import ActivationStatus, activate_account
from .models import AccountRegistration, AccountActivation, AuthSession, RoleChange, User, UserRole
from .pending_registration_views import (
    ActivationCodeReissueView, ActivationReissueSerializer,
    PendingAccountRegistrationSerializer, PendingAccountRegistrationView,
)
from .tokens import ACCESS_TOKEN_LIFETIME, issue_access_token
from . import tests_activation_service as concurrency_checks


@override_settings(ACCOUNT_ACTIVATION_URL="https://club.example/activar/")
class PendingRegistrationTests(TestCase):
    url = "/api/accounts/registro-pendiente/"

    def setUp(self):
        self.admin = User.objects.create_user(username="elena.vega", role=UserRole.SUPER_ADMIN)
        self.session = AuthSession.objects.create(
            user=self.admin, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME,
        )
        self.token = issue_access_token(self.session)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + self.token)
        self.data = {
            "request_id": str(uuid4()), "first_name": "Rocío", "last_name": "Mella Soto",
            "role": UserRole.GUARDIAN, "contact_phone": "+56912345678",
        }

    def post(self, **changes):
        data = {**self.data, **changes}
        if data.get('role') == UserRole.TEACHER:
            data.pop('contact_phone', None)
        return self.client.post(self.url, data, format="json")

    def test_admin_creates_inactive_account_and_receives_code_once(self):
        response = self.post()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["Pragma"], "no-cache")
        self.assertEqual(response.data["username"], "rocio.mella")
        self.assertEqual(response.data["account_state"], "pending_activation")
        user = User.objects.get(pk=response.data["id"])
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        activation_data = response.data["activation"]
        activation = AccountActivation.objects.get(pk=UUID(activation_data["id"]))
        self.assertEqual(activation.issued_by_id, self.admin.pk)
        self.assertTrue(activation.code_hash.startswith("argon2$argon2id$"))
        self.assertNotEqual(activation.code_hash, activation_data["code"])
        self.assertEqual(activation.expires_at.isoformat(), activation_data["expires_at"])
        self.assertTrue(activation_data["expires_at_display"])
        audit = AccountRegistration.objects.get(target=user)
        self.assertNotIn(activation_data["code"], json.dumps(audit.payload))
        self.assertNotIn(activation.code_hash, json.dumps(audit.payload))
        self.assertEqual(RoleChange.objects.get(target=user).new_role, UserRole.GUARDIAN)

    def test_teacher_can_be_created_pending(self):
        response = self.post(role=UserRole.TEACHER)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["role"], UserRole.TEACHER)
        self.assertFalse(User.objects.get(pk=response.data["id"]).is_active)

    def test_exact_retry_keeps_account_and_code_without_echoing_secret(self):
        first = self.post()
        repeated = self.post()
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.data["id"], first.data["id"])
        self.assertIsNone(repeated.data["activation"])
        self.assertNotIn(first.data["activation"]["code"], repeated.content.decode())
        self.assertEqual(AccountActivation.objects.count(), 1)
        self.assertEqual(AccountRegistration.objects.count(), 1)
        self.assertEqual(RoleChange.objects.count(), 1)
        self.assertIsNone(AccountActivation.objects.get().revoked_at)

    def test_retry_with_other_names_or_role_returns_conflict(self):
        first = self.post()
        for change in ({"first_name": "Paula"}, {"last_name": "Vera"}, {"role": UserRole.TEACHER}):
            with self.subTest(change=change):
                response = self.post(**change)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response["Cache-Control"], "no-store")
                self.assertNotIn(first.data["activation"]["code"], response.content.decode())
        self.assertEqual(AccountRegistration.objects.count(), 1)

    def test_legacy_request_id_cannot_be_reused_in_pending_flow(self):
        legacy = User.objects.create_user(username="rocio.mella", password="synthetic legacy password", role=UserRole.GUARDIAN)
        AccountRegistration.objects.create(
            actor=self.admin, target=legacy, request_id=UUID(self.data["request_id"]),
            payload={key: self.data[key] for key in ("first_name", "last_name", "role")},
        )
        self.assertEqual(self.post().status_code, 409)
        self.assertFalse(AccountActivation.objects.exists())

    def test_homonyms_receive_distinct_usernames(self):
        first = self.post()
        second = self.post(request_id=str(uuid4()))
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.data["username"], "rocio.mella2")

    def test_password_privileges_or_actor_fields_are_rejected(self):
        for field, value in {
            "password": "private synthetic example", "password_confirm": "private synthetic example",
            "is_active": True, "is_staff": True, "is_superuser": True,
            "actor_id": self.admin.pk, "username": "nombre.elegido",
        }.items():
            with self.subTest(field=field):
                response = self.post(**{field: value})
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.data)
                if "password" in field:
                    self.assertNotIn(value, response.content.decode())
        self.assertFalse(AccountRegistration.objects.exists())

    def test_ordinary_role_and_nonempty_names_required(self):
        for changes in ({"role": UserRole.SUPER_ADMIN}, {"role": ""}, {"first_name": " "}, {"last_name": ""}):
            with self.subTest(changes=changes):
                self.assertEqual(self.post(**changes).status_code, 400)
        self.assertFalse(AccountRegistration.objects.exists())

    def test_anonymous_user_has_no_access(self):
        self.client.credentials()
        self.assertEqual(self.post().status_code, 401)
        self.assertFalse(AccountRegistration.objects.exists())

    def test_teacher_and_guardian_cannot_create_accounts(self):
        for role in (UserRole.TEACHER, UserRole.GUARDIAN):
            with self.subTest(role=role):
                user = User.objects.create_user(username="prueba." + role, role=role)
                session = AuthSession.objects.create(user=user, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME)
                self.client.credentials(HTTP_AUTHORIZATION="Bearer " + issue_access_token(session))
                self.assertEqual(self.post().status_code, 403)
        self.assertFalse(AccountRegistration.objects.exists())

    def test_revoked_or_inactive_admin_session_is_rejected(self):
        AuthSession.objects.filter(pk=self.session.pk).update(revoked_at=timezone.now())
        self.assertEqual(self.post().status_code, 401)
        AuthSession.objects.filter(pk=self.session.pk).update(revoked_at=None)
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        self.assertEqual(self.post().status_code, 401)
        self.assertFalse(AccountRegistration.objects.exists())

    def test_role_is_checked_again_after_validation(self):
        original = PendingAccountRegistrationSerializer.is_valid

        def downgrade(serializer, *args, **kwargs):
            result = original(serializer, *args, **kwargs)
            User.objects.filter(pk=self.admin.pk).update(role=UserRole.TEACHER)
            return result

        with patch.object(PendingAccountRegistrationSerializer, "is_valid", new=downgrade):
            self.assertEqual(self.post().status_code, 403)
        self.assertFalse(AccountRegistration.objects.exists())

    def test_activation_issuance_failure_rolls_back_account_and_all_audits(self):
        with patch("accounts.pending_registration_views.issue_activation_code", side_effect=RuntimeError("synthetic failure")):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(RoleChange.objects.exists())
        self.assertFalse(AccountRegistration.objects.exists())
        self.assertFalse(AccountActivation.objects.exists())

    def test_pending_account_rejects_login_and_can_be_activated_by_service(self):
        response = self.post()
        data = response.data
        password = "piedras nubes reman por el lago"
        anonymous = APIClient()
        credentials = {"username": data["username"], "password": password}
        self.assertEqual(anonymous.post("/api/auth/login/", credentials, format="json").status_code, 401)
        result = activate_account(username=data["username"], code=data["activation"]["code"], new_password=password)
        self.assertEqual(result.status, ActivationStatus.ACTIVATED)
        self.assertEqual(anonymous.post("/api/auth/login/", credentials, format="json").status_code, 200)
        repeated = self.post()
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.data["account_state"], "active")
        self.assertIsNone(repeated.data["activation"])

    def test_old_registration_url_rejects_admin_selected_password(self):
        password = "piedras nubes reman por el lago"
        response = self.client.post("/api/accounts/registro/", {
            **self.data, "password": password, "password_confirm": password,
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(AccountRegistration.objects.exists())

    def test_old_registration_url_uses_pending_flow_for_names_only(self):
        response = self.client.post("/api/accounts/registro/", self.data, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertFalse(User.objects.get(pk=response.data["id"]).has_usable_password())
        self.assertIsNotNone(response.data["activation"])

    def test_pending_account_cannot_be_enabled_via_generic_access_endpoint(self):
        created = self.post()
        target = User.objects.get(pk=created.data["id"])
        response = self.client.patch(f"/api/accounts/{target.pk}/access/", {"is_active": True}, format="json")
        self.assertEqual(response.status_code, 400)
        target.refresh_from_db()
        self.assertFalse(target.is_active)
        self.assertIsNone(AccountActivation.objects.get(user=target).consumed_at)

    def test_disabling_pending_account_revokes_its_activation_code(self):
        created = self.post()
        target = User.objects.get(pk=created.data["id"])
        response = self.client.patch(f"/api/accounts/{target.pk}/access/", {"is_active": False}, format="json")
        self.assertEqual(response.status_code, 204)
        self.assertIsNotNone(AccountActivation.objects.get(user=target).revoked_at)
        result = activate_account(
            username=target.username, code=created.data["activation"]["code"],
            new_password="piedras nubes reman por el lago",
        )
        self.assertEqual(result.status, ActivationStatus.INVALID)

    def test_account_list_marks_pending_without_exposing_code_or_hash(self):
        created = self.post()
        user_id = created.data["id"]
        response = self.client.get("/api/accounts/?role=guardian&page=1")
        self.assertEqual(response.status_code, 200)
        account = next(row for row in response.data["results"] if row["id"] == user_id)
        self.assertTrue(account["requires_activation"])
        self.assertTrue(account["can_issue_activation"])
        self.assertFalse(account["can_manage_access"])
        self.assertNotIn(created.data["activation"]["code"], response.content.decode())
        self.assertNotIn(AccountActivation.objects.get(user_id=user_id).code_hash, response.content.decode())


@skipUnlessDBFeature("has_select_for_update")
@override_settings(ACCOUNT_ACTIVATION_URL="https://club.example/activar/")
class PendingRegistrationConcurrencyTests(TransactionTestCase):
    observed_races = 0

    def test_two_identical_requests_create_one_account_and_reveal_code_once(self):
        admin = User.objects.create_user(username="elena.vega", role=UserRole.SUPER_ADMIN)
        session = AuthSession.objects.create(user=admin, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME)
        token = issue_access_token(session)
        data = {
            "request_id": str(uuid4()), "first_name": "Rocío", "last_name": "Mella Soto",
            "role": UserRole.GUARDIAN, "contact_phone": "+56912345678",
        }

        def submit():
            request = APIRequestFactory().post(
                "/api/accounts/registro-pendiente/", data, format="json",
                HTTP_AUTHORIZATION="Bearer " + token,
            )
            return PendingAccountRegistrationView.as_view()(request)

        results = concurrency_checks.ActivationConcurrencyTests.race(
            self, [submit, submit], lock_user_id=admin.pk,
        )
        self.assertCountEqual([result.status_code for result in results], [201, 200])
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(AccountRegistration.objects.count(), 1)
        self.assertEqual(RoleChange.objects.count(), 1)
        self.assertEqual(AccountActivation.objects.count(), 1)
        first = next(result for result in results if result.status_code == 201)
        repeated = next(result for result in results if result.status_code == 200)
        self.assertEqual(first.data["id"], repeated.data["id"])
        self.assertIsNone(repeated.data["activation"])
        self.assertEqual(activate_account(
            username=first.data["username"], code=first.data["activation"]["code"],
            new_password="piedras nubes reman por el lago",
        ).status, ActivationStatus.ACTIVATED)


@override_settings(ACCOUNT_ACTIVATION_URL="https://club.example/activar/")
class ActivationReissueTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username="elena.vega", role=UserRole.SUPER_ADMIN)
        session = AuthSession.objects.create(user=self.admin, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + issue_access_token(session))
        response = self.client.post("/api/accounts/registro-pendiente/", {
            "request_id": str(uuid4()), "first_name": "Rocío", "last_name": "Mella",
            "role": UserRole.GUARDIAN, "contact_phone": "+56912345678",
        }, format="json")
        self.created = response.data
        self.user = User.objects.get(pk=self.created["id"])
        self.url = f"/api/accounts/{self.user.pk}/codigo-activacion/"
        self.request_id = str(uuid4())

    def post(self, **changes):
        return self.client.post(self.url, {"request_id": self.request_id, **changes}, format="json")

    def test_reissue_revokes_previous_and_delivers_new_code(self):
        response = self.post()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.data["activation"]["id"], self.request_id)
        old = AccountActivation.objects.get(pk=self.created["activation"]["id"])
        self.assertIsNotNone(old.revoked_at)
        self.assertEqual(activate_account(
            username=self.user.username, code=self.created["activation"]["code"],
            new_password="piedras nubes reman por el lago",
        ).status, ActivationStatus.INVALID)
        self.assertEqual(activate_account(
            username=self.user.username, code=response.data["activation"]["code"],
            new_password="piedras nubes reman por el lago",
        ).status, ActivationStatus.ACTIVATED)

    def test_replay_does_not_emit_again_or_reveal_code(self):
        first = self.post()
        repeated = self.post()
        self.assertEqual(repeated.status_code, 200)
        self.assertIsNone(repeated.data["activation"])
        self.assertNotIn(first.data["activation"]["code"], repeated.content.decode())
        self.assertEqual(AccountActivation.objects.count(), 2)
        self.assertIsNone(AccountActivation.objects.get(pk=self.request_id).revoked_at)

    def test_other_account_cannot_reuse_request_identifier(self):
        self.post()
        other = self.client.post("/api/accounts/registro-pendiente/", {
            "request_id": str(uuid4()), "first_name": "Diana", "last_name": "Salas",
            "role": UserRole.TEACHER,
        }, format="json")
        response = self.client.post(f"/api/accounts/{other.data['id']}/codigo-activacion/", {
            "request_id": self.request_id,
        }, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertIsNone(AccountActivation.objects.get(pk=other.data["activation"]["id"]).revoked_at)

    def test_other_admin_cannot_replay_original_admin_request(self):
        self.post()
        other = User.objects.create_user(username="ines.salas", role=UserRole.SUPER_ADMIN)
        session = AuthSession.objects.create(user=other, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + issue_access_token(session))
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(AccountActivation.objects.count(), 2)

    def test_missing_or_invalid_id_and_extra_privileges_rejected(self):
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 400)
        self.assertEqual(self.post(request_id="incorrecto").status_code, 400)
        self.assertEqual(self.post(is_active=True).status_code, 400)
        self.assertEqual(AccountActivation.objects.count(), 1)

    def test_anonymous_and_ordinary_accounts_denied(self):
        self.client.credentials()
        self.assertEqual(self.post().status_code, 401)
        for role in (UserRole.GUARDIAN, UserRole.TEACHER):
            user = User.objects.create_user(username="cuenta." + role, role=role)
            session = AuthSession.objects.create(user=user, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME)
            self.client.credentials(HTTP_AUTHORIZATION="Bearer " + issue_access_token(session))
            self.assertEqual(self.post().status_code, 403)
        self.assertEqual(AccountActivation.objects.count(), 1)

    def test_current_admin_role_rechecked_even_for_replay(self):
        self.post()
        original = ActivationReissueSerializer.is_valid

        def downgrade(serializer, *args, **kwargs):
            valid = original(serializer, *args, **kwargs)
            User.objects.filter(pk=self.admin.pk).update(role=UserRole.TEACHER)
            return valid

        with patch.object(ActivationReissueSerializer, "is_valid", new=downgrade):
            self.assertEqual(self.post().status_code, 403)

    def test_legacy_account_without_new_registration_mode_cannot_reissue(self):
        legacy = User.objects.create_user(username="paula.vera", role=UserRole.GUARDIAN, is_active=False)
        AccountRegistration.objects.create(actor=self.admin, target=legacy, request_id=uuid4(), payload={})
        response = self.client.post(f"/api/accounts/{legacy.pk}/codigo-activacion/", {
            "request_id": self.request_id,
        }, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(AccountActivation.objects.count(), 1)

    def test_activated_account_cannot_use_reissue_as_password_recovery(self):
        activate_account(username=self.user.username, code=self.created["activation"]["code"],
                         new_password="piedras nubes reman por el lago")
        self.assertEqual(self.post().status_code, 403)
        accounts = self.client.get("/api/accounts/?role=guardian&page=1").data["results"]
        account = next(item for item in accounts if item["id"] == self.user.pk)
        self.assertFalse(account["requires_activation"])
        self.assertFalse(account["can_issue_activation"])
        self.assertTrue(account["can_manage_access"])

    def test_cancelled_initial_code_can_be_explicitly_reissued(self):
        self.client.patch(f"/api/accounts/{self.user.pk}/access/", {"is_active": False}, format="json")
        self.assertEqual(self.post().status_code, 201)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_unexpected_reissue_failure_preserves_previous_code(self):
        with patch("accounts.pending_registration_views.issue_activation_code", side_effect=RuntimeError("synthetic failure")):
            with self.assertRaises(RuntimeError):
                self.post()
        self.assertIsNone(AccountActivation.objects.get(pk=self.created["activation"]["id"]).revoked_at)
        self.assertEqual(AccountActivation.objects.count(), 1)


@skipUnlessDBFeature("has_select_for_update")
@override_settings(ACCOUNT_ACTIVATION_URL="https://club.example/activar/")
class ReissueConcurrencyTests(TransactionTestCase):
    observed_races = 0

    def test_two_identical_reissues_reveal_one_code_and_do_not_revoke_it_again(self):
        admin = User.objects.create_user(username="elena.vega", role=UserRole.SUPER_ADMIN)
        session = AuthSession.objects.create(user=admin, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME)
        token = issue_access_token(session)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer " + token)
        created = client.post("/api/accounts/registro-pendiente/", {
            "request_id": str(uuid4()), "first_name": "Rocío", "last_name": "Mella",
            "role": UserRole.GUARDIAN, "contact_phone": "+56912345678",
        }, format="json").data
        identifier = str(uuid4())

        def submit():
            request = APIRequestFactory().post("/api/accounts/codigo-activacion/", {
                "request_id": identifier,
            }, format="json", HTTP_AUTHORIZATION="Bearer " + token)
            return ActivationCodeReissueView.as_view()(request, user_id=created["id"])

        results = concurrency_checks.ActivationConcurrencyTests.race(
            self, [submit, submit], lock_user_id=admin.pk,
        )
        self.assertCountEqual([result.status_code for result in results], [201, 200])
        self.assertEqual(AccountActivation.objects.count(), 2)
        current = AccountActivation.objects.get(pk=identifier)
        self.assertIsNone(current.revoked_at)
        self.assertEqual(sum(result.data["activation"] is not None for result in results), 1)
