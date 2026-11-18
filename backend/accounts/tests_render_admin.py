from io import StringIO
import os
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from .models import AccountAccessChange, RoleChange, User, UserRole
from .tests_activation_service import PASSWORD_A, PASSWORD_B


@override_settings(IS_RENDER_PROFILE=True)
class RenderAdminTests(TestCase):
    def invoke(self, password=PASSWORD_A, username='admin_demo'):
        output = StringIO()
        with patch.dict(os.environ, {'CLUB_INITIAL_ADMIN_PASSWORD': password, 'CLUB_INITIAL_ADMIN_USERNAME': username}):
            call_command('initialize_render_admin', stdout=output)
        return output.getvalue()

    def test_creates_only_one_hashed_admin_and_audit_without_echoing_password(self):
        output = self.invoke()
        user = User.objects.get(username='admin_demo')
        self.assertTrue(user.check_password(PASSWORD_A))
        self.assertTrue(user.is_active and user.is_staff and user.is_superuser)
        self.assertEqual(user.role, UserRole.SUPER_ADMIN)
        self.assertEqual(RoleChange.objects.filter(target=user).count(), 1)
        self.assertEqual(AccountAccessChange.objects.filter(target=user).count(), 1)
        self.assertNotIn(PASSWORD_A, output)

    def test_restart_never_resets_password_or_duplicates_audit(self):
        self.invoke()
        self.invoke(password=PASSWORD_B)
        self.assertEqual(User.objects.count(), 1)
        self.assertTrue(User.objects.get().check_password(PASSWORD_A))
        self.assertEqual(RoleChange.objects.count(), 1)

    def test_missing_initial_secret_fails_without_creating_user(self):
        with self.assertRaises(CommandError):
            self.invoke(password='')
        self.assertFalse(User.objects.exists())

    def test_weak_password_is_rejected_without_echoing_or_creating(self):
        with self.assertRaises(CommandError) as error:
            self.invoke(password='123456789012345')
        self.assertNotIn('123456789012345', str(error.exception))
        self.assertFalse(User.objects.exists())

    def test_existing_ordinary_user_cannot_be_promoted(self):
        ordinary = User.objects.create_user(username='admin_demo', role=UserRole.GUARDIAN)
        with self.assertRaises(CommandError):
            self.invoke()
        ordinary.refresh_from_db()
        self.assertEqual(ordinary.role, UserRole.GUARDIAN)
        self.assertFalse(ordinary.is_staff or ordinary.is_superuser)

    def test_does_not_create_additional_privileged_account(self):
        self.invoke()
        with self.assertRaises(CommandError):
            self.invoke(username='another_admin')
        self.invoke(password='', username='another_admin')
        self.assertEqual(User.objects.count(), 1)

    @override_settings(IS_RENDER_PROFILE=False)
    def test_cannot_run_against_local_profile(self):
        with self.assertRaises(CommandError):
            self.invoke()
        self.assertFalse(User.objects.exists())

    def test_audit_failure_rolls_back_account_creation(self):
        with patch('accounts.management.commands.initialize_render_admin.RoleChange.objects.create', side_effect=RuntimeError('synthetic')):
            with self.assertRaises(RuntimeError):
                self.invoke()
        self.assertFalse(User.objects.exists())
