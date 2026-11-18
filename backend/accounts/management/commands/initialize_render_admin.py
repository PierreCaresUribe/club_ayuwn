"""Primer administrador, mediante secreto del entorno y sin restablecer cuentas."""
import os

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.views.decorators.debug import sensitive_variables

from accounts.models import AccountAccessChange, RoleChange, User, UserRole


class Command(BaseCommand):
    help = "Inicializa una única cuenta administradora del entorno Render. Nunca cambia contraseñas existentes."

    @sensitive_variables()
    @transaction.atomic
    def handle(self, *args, **options):
        if not getattr(settings, "IS_RENDER_PROFILE", False):
            raise CommandError("Este comando solo está habilitado en el perfil Render.")
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [792420180512])
        username = os.environ.get("CLUB_INITIAL_ADMIN_USERNAME", "admin_demo")
        existing = User.objects.select_for_update().filter(username__iexact=username).first()
        if existing is not None:
            if not (existing.role == UserRole.SUPER_ADMIN and existing.is_active and existing.is_staff and existing.is_superuser):
                raise CommandError("El nombre solicitado pertenece a otra cuenta; no se modificará.")
            self.stdout.write("La cuenta administradora ya existe; no se modificó.")
            return
        other_admin = User.objects.filter(role=UserRole.SUPER_ADMIN).exists()
        password = os.environ.get("CLUB_INITIAL_ADMIN_PASSWORD", "")
        if other_admin:
            if password:
                raise CommandError("Ya existe administración. Este comando no crea administradores adicionales.")
            self.stdout.write("Administración existente; no se crearon cuentas.")
            return
        if not password:
            raise CommandError("Configura el secreto de la primera cuenta administradora en Render.")
        user = User(
            username=username, first_name=os.environ.get("CLUB_INITIAL_ADMIN_FIRST_NAME", ""),
            last_name=os.environ.get("CLUB_INITIAL_ADMIN_LAST_NAME", ""),
            role=UserRole.SUPER_ADMIN, is_active=True, is_staff=True, is_superuser=True,
        )
        try:
            if len(password) > settings.PASSWORD_MAX_LENGTH:
                raise ValidationError("Password too long")
            validate_password(password, user=user)
            user.set_password(password)
            user.full_clean()
        except ValidationError:
            raise CommandError("Revisa el nombre y la fortaleza de la contraseña inicial; no se creó la cuenta.") from None
        user.save()
        RoleChange.objects.create(actor=user, target=user, previous_role="", new_role=UserRole.SUPER_ADMIN)
        AccountAccessChange.objects.create(actor=user, target=user, previous_active=False, new_active=True)
        self.stdout.write("Cuenta administradora inicial creada; su contraseña no se muestra.")
