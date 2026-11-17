from secrets import token_urlsafe

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, models, transaction
from django.utils import timezone

from accounts.models import User, UserRole
from club.models import Guardianship, GuardianshipChange, GuardianshipKind, Student, TrainingGroup


DEMO_FAMILIES = [
    (
        "camila.soto", "Camila", "Soto Leiva",
        ["Martina Rojas Soto", "Antonia Rojas Soto", "Emilia Rojas Soto"],
    ),
    (
        "paula.reyes", "Paula", "Reyes Vidal",
        ["Javiera Fuentes Reyes", "Isidora Fuentes Reyes", "Florencia Fuentes Reyes"],
    ),
    (
        "daniela.morales", "Daniela", "Morales Vega",
        ["Catalina Pérez Morales", "Trinidad Pérez Morales"],
    ),
]



DEMO_TEACHERS = [
    ("valentina.munoz", "Valentina", "Muñoz Díaz"),
    ("francisca.herrera", "Francisca", "Herrera Lagos"),
]

DEMO_GROUPS = {
    "Escuela formativa": [
        "Martina Rojas Soto", "Antonia Rojas Soto",
        "Emilia Rojas Soto", "Catalina Pérez Morales",
    ],
    "Patinaje intermedio": [
        "Javiera Fuentes Reyes", "Isidora Fuentes Reyes",
        "Florencia Fuentes Reyes", "Trinidad Pérez Morales",
    ],
}
class Command(BaseCommand):
    help = "Carga las familias, docentes y grupos ficticios para la demostración local."

    def handle(self, *args, **options):
        connection.ensure_connection()
        info = connection.connection.info
        if not settings.DEBUG or info.host != "127.0.0.1" or info.dbname != "club_ayuwn":
            raise CommandError("Ejecuta esta carga en la base de desarrollo local club_ayuwn.")

        credentials = []
        with transaction.atomic():
            # Serializa las ejecuciones simultáneas del comando.
            actor = User.objects.select_for_update().filter(
                username="admin_local", role=UserRole.SUPER_ADMIN, is_active=True
            ).first()
            if actor is None:
                raise CommandError("Falta la cuenta administradora local autorizada.")

            for username, first_name, last_name, students in DEMO_FAMILIES:
                guardian, created = User.objects.get_or_create(
                    username=username,
                    defaults={
                        "first_name": first_name,
                        "last_name": last_name,
                        "role": UserRole.GUARDIAN,
                    },
                )
                if created:
                    password = token_urlsafe(18)
                    guardian.set_password(password)
                    guardian.save(update_fields=["password"])
                    credentials.append((username, password))
                if (
                    guardian.role != UserRole.GUARDIAN
                    or not guardian.is_active
                    or guardian.is_staff
                    or guardian.is_superuser
                    or guardian.first_name != first_name
                    or guardian.last_name != last_name
                ):
                    raise CommandError(f"La cuenta {username} ya existe con otros datos.")

                for name in students:
                    if Student.objects.filter(display_name=name).count() > 1:
                        raise CommandError(f"Hay fichas duplicadas para {name}.")
                    student, _ = Student.objects.get_or_create(display_name=name)
                    now = timezone.now()
                    links = Guardianship.objects.filter(
                        student=student,
                        kind=GuardianshipKind.PRIMARY,
                        revoked_at__isnull=True,
                    ).filter(
                        models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now)
                    )
                    if links.exists():
                        if (
                            links.count() != 1
                            or not links.filter(guardian__role=UserRole.GUARDIAN, guardian__is_active=True, starts_at__lte=now).exists()
                        ):
                            raise CommandError(f"La tutela de {name} requiere revisión.")
                        continue

                    link = Guardianship.objects.create(
                        guardian=guardian,
                        student=student,
                        kind=GuardianshipKind.PRIMARY,
                        can_view=True,
                    )
                    GuardianshipChange.objects.create(
                        actor=actor,
                        guardianship=link,
                        action=GuardianshipChange.Action.CREATED,
                        changes={
                            "can_view": True,
                            "can_justify_absence": False,
                            "can_pay": False,
                        },
                    )


            for username, first_name, last_name in DEMO_TEACHERS:
                teacher, created = User.objects.get_or_create(
                    username=username,
                    defaults={
                        "first_name": first_name, "last_name": last_name,
                        "role": UserRole.TEACHER,
                    },
                )
                if created:
                    password = token_urlsafe(18)
                    teacher.set_password(password)
                    teacher.save(update_fields=["password"])
                    credentials.append((username, password))
                if (
                    teacher.role != UserRole.TEACHER
                    or not teacher.is_active or teacher.is_staff or teacher.is_superuser
                    or teacher.first_name != first_name or teacher.last_name != last_name
                ):
                    raise CommandError(f"La cuenta {username} ya existe con otros datos.")

            for group_name, names in DEMO_GROUPS.items():
                if TrainingGroup.objects.filter(name=group_name).count() > 1:
                    raise CommandError(f"Hay grupos duplicados para {group_name}.")
                group, _ = TrainingGroup.objects.get_or_create(name=group_name)
                Student.objects.filter(
                    display_name__in=names, current_group__isnull=True
                ).update(current_group=group)
        self.stdout.write("Demostración lista: 3 apoderadas, 8 alumnas, 2 docentes y 2 grupos.")
        for username, password in credentials:
            self.stdout.write(f"Cuenta nueva: {username} | Contraseña: {password}")
        if not credentials:
            self.stdout.write("Las cuentas existentes conservan sus contraseñas y facultades.")
