from datetime import timedelta
from unittest.mock import patch
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.utils import timezone

from .activation_codes import hash_activation_code, verify_activation_code
from .models import AccountActivation, User, UserRole


@override_settings(
    ACCOUNT_ACTIVATION_CODE_TTL=timedelta(minutes=30),
    ACCOUNT_ACTIVATION_MAX_ATTEMPTS=5,
)
class AccountActivationModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.issuer = User.objects.create_user(username="ensayo.emisora", role=UserRole.SUPER_ADMIN)
        cls.recipient = User.objects.create_user(username="ensayo.destinataria", role=UserRole.GUARDIAN)
        cls.other_recipient = User.objects.create_user(username="ensayo.otra", role=UserRole.GUARDIAN)
        cls.code = "ABCD-EFGH-JKLM"
        cls.encoded = hash_activation_code(cls.code)

    def create_code(self, **changes):
        return AccountActivation.objects.create(**{
            "user": self.recipient, "issued_by": self.issuer,
            "code_hash": self.encoded, **changes,
        })

    def assert_constraint(self, constraint, operation):
        with self.assertRaises(IntegrityError) as raised:
            with transaction.atomic():
                operation()
        self.assertEqual(raised.exception.__cause__.diag.constraint_name, constraint)

    def test_hash_roundtrip_and_server_defaults(self):
        before = timezone.now()
        activation = self.create_code()
        after = timezone.now()
        activation.refresh_from_db()
        self.assertIsInstance(activation.pk, UUID)
        self.assertEqual(activation.issued_by_id, self.issuer.pk)
        self.assertTrue(before <= activation.created_at <= after)
        self.assertTrue(before + timedelta(minutes=30) <= activation.expires_at <= after + timedelta(minutes=30))
        self.assertEqual((activation.failed_attempts, activation.max_attempts), (0, 5))
        self.assertIsNone(activation.consumed_at)
        self.assertIsNone(activation.revoked_at)
        self.assertTrue(verify_activation_code(
            self.code, activation.code_hash, expires_at=activation.expires_at,
            failed_attempts=activation.failed_attempts, max_attempts=activation.max_attempts,
        ))

    def test_plaintext_is_rejected_by_database(self):
        self.assert_constraint(
            "accounts_activation_hash_argon2id",
            lambda: self.create_code(code_hash=self.code),
        )

    def test_policy_change_does_not_extend_existing_invitation(self):
        earlier = self.create_code()
        original_expiry = earlier.expires_at
        before = timezone.now()
        with override_settings(ACCOUNT_ACTIVATION_CODE_TTL=timedelta(hours=24)):
            earlier.refresh_from_db()
            self.assertEqual(earlier.expires_at, original_expiry)
            newer = self.create_code(user=self.other_recipient)
        after = timezone.now()
        newer.refresh_from_db()
        self.assertTrue(before + timedelta(hours=24) <= newer.expires_at <= after + timedelta(hours=24))
        earlier.refresh_from_db()
        self.assertEqual(earlier.expires_at, original_expiry)

    def test_second_unclosed_code_is_rejected_even_without_model_validation(self):
        self.create_code()
        self.assert_constraint("accounts_activation_one_unclosed", self.create_code)

    def test_unclosed_code_for_another_user_is_allowed(self):
        self.create_code()
        self.create_code(user=self.other_recipient)
        self.assertEqual(AccountActivation.objects.count(), 2)

    def test_expired_code_must_be_closed_explicitly_before_reissue(self):
        past = timezone.now() - timedelta(hours=1)
        with patch("django.utils.timezone.now", return_value=past):
            activation = self.create_code()
        self.assertLess(activation.expires_at, timezone.now())
        self.assert_constraint("accounts_activation_one_unclosed", self.create_code)

    def test_consumed_and_revoked_codes_preserved_when_reissuing(self):
        first = self.create_code()
        AccountActivation.objects.filter(pk=first.pk).update(consumed_at=timezone.now())
        second = self.create_code()
        AccountActivation.objects.filter(pk=second.pk).update(revoked_at=timezone.now())
        self.create_code()
        self.assertEqual(AccountActivation.objects.count(), 3)

    def test_attempts_cannot_exceed_limit(self):
        self.assert_constraint(
            "accounts_activation_attempts_bound",
            lambda: self.create_code(failed_attempts=6),
        )

    def test_attempt_limit_cannot_be_zero(self):
        self.assert_constraint(
            "accounts_activation_positive_limit",
            lambda: self.create_code(max_attempts=0),
        )

    def test_negative_attempts_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_code(failed_attempts=-1)

    def test_expiry_must_follow_creation(self):
        activation = self.create_code()
        self.assert_constraint(
            "accounts_activation_expiry_order",
            lambda: AccountActivation.objects.filter(pk=activation.pk).update(expires_at=activation.created_at),
        )

    def test_consumption_cannot_precede_creation_or_reach_expiry(self):
        activation = self.create_code()
        for invalid_time in (activation.created_at - timedelta(seconds=1), activation.expires_at):
            with self.subTest(invalid_time=invalid_time):
                self.assert_constraint(
                    "accounts_activation_valid_consumption",
                    lambda: AccountActivation.objects.filter(pk=activation.pk).update(consumed_at=invalid_time),
                )

    def test_exhausted_code_cannot_be_marked_consumed(self):
        activation = self.create_code()
        self.assert_constraint(
            "accounts_activation_valid_consumption",
            lambda: AccountActivation.objects.filter(pk=activation.pk).update(
                failed_attempts=5, consumed_at=timezone.now(),
            ),
        )

    def test_revocation_cannot_precede_issuance(self):
        activation = self.create_code()
        self.assert_constraint(
            "accounts_activation_revocation_order",
            lambda: AccountActivation.objects.filter(pk=activation.pk).update(
                revoked_at=activation.created_at - timedelta(seconds=1),
            ),
        )

    def test_consumed_and_revoked_are_mutually_exclusive(self):
        activation = self.create_code()
        now = timezone.now()
        self.assert_constraint(
            "accounts_activation_terminal_state",
            lambda: AccountActivation.objects.filter(pk=activation.pk).update(consumed_at=now, revoked_at=now),
        )

    def test_issuer_and_recipient_deletions_preserve_history(self):
        self.create_code()
        for user in (self.issuer, self.recipient):
            with self.subTest(user=user.username):
                with self.assertRaises(ProtectedError):
                    user.delete()
        self.assertEqual(AccountActivation.objects.count(), 1)
