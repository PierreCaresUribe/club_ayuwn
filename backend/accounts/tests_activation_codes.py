from datetime import datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.contrib.auth.hashers import identify_hasher
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from .activation_codes import (
    CODE_ALPHABET, activation_attempt_limit, activation_expires_at,
    generate_activation_code, hash_activation_code, normalize_activation_code,
    verify_activation_code,
)


@override_settings(
    ACCOUNT_ACTIVATION_CODE_TTL=timedelta(minutes=30),
    ACCOUNT_ACTIVATION_MAX_ATTEMPTS=5,
)
class ActivationCodeTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.code = "ABCD-EFGH-JKLM"
        cls.encoded = hash_activation_code(cls.code)

    def setUp(self):
        self.now = datetime(2026, 11, 17, 12, tzinfo=datetime_timezone.utc)
        self.clock = patch("accounts.activation_codes.timezone.now", return_value=self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def verify(self, code=None, **changes):
        state = {
            "expires_at": self.now + timedelta(minutes=30),
            "failed_attempts": 0, "max_attempts": 5,
            "consumed_at": None, "revoked_at": None,
            **changes,
        }
        return verify_activation_code(code or self.code, self.encoded, **state)

    def test_generated_code_is_copyable_and_hash_verifiable(self):
        code = generate_activation_code()
        groups = code.split("-")
        self.assertEqual([len(group) for group in groups], [4, 4, 4])
        self.assertTrue(all(char in CODE_ALPHABET for char in code.replace("-", "")))
        self.assertTrue(verify_activation_code(
            code, hash_activation_code(code), expires_at=activation_expires_at(),
            failed_attempts=0, max_attempts=activation_attempt_limit(),
        ))

    def test_hash_is_argon2id_and_salted(self):
        second_hash = hash_activation_code(self.code)
        self.assertEqual(identify_hasher(self.encoded).algorithm, "argon2")
        self.assertEqual(self.encoded.split("$")[1], "argon2id")
        self.assertNotEqual(self.encoded, second_hash)
        self.assertNotIn(normalize_activation_code(self.code), self.encoded)

    def test_accepts_copy_with_spaces_and_lowercase(self):
        self.assertTrue(self.verify("  abcd efgh jklm\n"))

    def test_rejects_a_wrong_code(self):
        self.assertFalse(self.verify("ABCD-EFGH-JKLN"))

    def test_rejects_malformed_input(self):
        for code in (None, "", "A" * 65, "0000-1111-OOOO", "ABCD-EFGH-JKL!", "ABCD-EFGH-JKLM-extra"):
            with self.subTest(kind=type(code).__name__):
                self.assertIsNone(normalize_activation_code(code))
                self.assertFalse(verify_activation_code(
                    code, self.encoded, expires_at=activation_expires_at(),
                    failed_attempts=0, max_attempts=5,
                ))

    def test_hash_error_does_not_echo_input(self):
        invalid = "dato-invalido-no-publicar"
        with self.assertRaises(ValueError) as error:
            hash_activation_code(invalid)
        self.assertNotIn(invalid, str(error.exception))

    def test_rejects_code_at_exact_expiry_and_after(self):
        self.assertFalse(self.verify(expires_at=self.now))
        self.assertFalse(self.verify(expires_at=self.now - timedelta(seconds=1)))

    def test_accepts_code_just_before_expiry(self):
        self.assertTrue(self.verify(expires_at=self.now + timedelta(microseconds=1)))

    def test_rejects_a_consumed_code(self):
        self.assertFalse(self.verify(consumed_at=self.now - timedelta(minutes=1)))

    def test_rejects_a_revoked_code(self):
        self.assertFalse(self.verify(revoked_at=self.now - timedelta(minutes=1)))

    def test_rejects_code_when_attempt_limit_is_reached(self):
        self.assertTrue(self.verify(failed_attempts=4))
        self.assertFalse(self.verify(failed_attempts=5))
        self.assertFalse(self.verify(failed_attempts=6))

    def test_rejects_invalid_attempt_state_and_naive_expiry(self):
        self.assertFalse(self.verify(failed_attempts=-1))
        self.assertFalse(self.verify(failed_attempts=True))
        self.assertFalse(self.verify(max_attempts=0))
        self.assertFalse(self.verify(expires_at=self.now.replace(tzinfo=None)))
        self.assertFalse(self.verify(expires_at=None))
        self.assertFalse(self.verify(expires_at="2099-01-01T00:00:00Z"))

    def test_rejects_missing_stored_hash(self):
        self.assertFalse(verify_activation_code(
            self.code, None, expires_at=activation_expires_at(),
            failed_attempts=0, max_attempts=5,
        ))

    def test_expiry_comes_from_server_and_configuration(self):
        self.assertEqual(activation_expires_at(), self.now + timedelta(minutes=30))
        with override_settings(ACCOUNT_ACTIVATION_CODE_TTL=timedelta(minutes=10)):
            self.assertEqual(activation_expires_at(), self.now + timedelta(minutes=10))

    def test_day_long_invitation_accepts_before_boundary_and_rejects_at_expiry(self):
        with override_settings(ACCOUNT_ACTIVATION_CODE_TTL=timedelta(hours=24)):
            expiry = activation_expires_at()
        self.assertEqual(expiry, self.now + timedelta(hours=24))
        with patch("accounts.activation_codes.timezone.now", return_value=expiry - timedelta(seconds=1)):
            self.assertTrue(self.verify(expires_at=expiry))
        with patch("accounts.activation_codes.timezone.now", return_value=expiry):
            self.assertFalse(self.verify(expires_at=expiry))

    def test_invalid_policy_configuration_is_rejected(self):
        with override_settings(ACCOUNT_ACTIVATION_CODE_TTL=timedelta(0)):
            with self.assertRaises(ImproperlyConfigured):
                activation_expires_at()
        with override_settings(ACCOUNT_ACTIVATION_MAX_ATTEMPTS=0):
            with self.assertRaises(ImproperlyConfigured):
                activation_attempt_limit()
