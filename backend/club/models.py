import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class TrainingGroup(models.Model):
    name = models.CharField(max_length=120)


class StudentCategory(models.TextChoices):
    INICIO = "INICIO", "Inicio"
    INTERMEDIO = "INTERMEDIO", "Intermedio"
    PREPARACION = "PREPARACION", "Preparación"
    FEDERADA = "FEDERADA", "Federada"


class Student(models.Model):
    revision = models.PositiveIntegerField(default=0, editable=False)
    display_name = models.CharField(max_length=150)
    # Existing records keep NULL until their initial level is explicitly recorded.
    category = models.CharField(max_length=11, choices=StudentCategory.choices, null=True, blank=True)
    current_group = models.ForeignKey(
        TrainingGroup,
        on_delete=models.PROTECT,
        related_name="current_students",
        null=True,
        blank=True,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(category__isnull=True) | models.Q(category__in=StudentCategory.values),
                name="club_student_valid_category",
            ),
        ]


class GuardianshipKind(models.TextChoices):
    PRIMARY = "primary", "Apoderado principal"
    SECONDARY = "secondary", "Segundo adulto autorizado"


class Guardianship(models.Model):
    guardian = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="guardianships"
    )
    student = models.ForeignKey(
        Student, on_delete=models.PROTECT, related_name="guardianships"
    )
    kind = models.CharField(max_length=9, choices=GuardianshipKind.choices)
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    can_view = models.BooleanField(default=False)
    can_justify_absence = models.BooleanField(default=False)
    can_pay = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=GuardianshipKind.values),
                name="club_guardianship_valid_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(ends_at__isnull=True)
                | models.Q(ends_at__gt=models.F("starts_at")),
                name="club_guardianship_valid_period",
            ),
        ]


class TeachingAssignment(models.Model):
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="teaching_assignments",
    )
    group = models.ForeignKey(
        TrainingGroup, on_delete=models.PROTECT, related_name="teaching_assignments"
    )
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    is_substitution = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__isnull=True)
                | models.Q(ends_at__gt=models.F("starts_at")),
                name="club_assignment_valid_period",
            ),
            models.CheckConstraint(
                condition=models.Q(is_substitution=False)
                | models.Q(ends_at__isnull=False),
                name="club_substitution_requires_end",
            ),
        ]


class GuardianshipChange(models.Model):
    class Action(models.TextChoices):
        CREATED = "created", "Creación"
        UPDATED = "updated", "Cambio de facultades"
        REVOKED = "revoked", "Revocación"

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    guardianship = models.ForeignKey(Guardianship, on_delete=models.PROTECT)
    action = models.CharField(max_length=7, choices=Action.choices)
    changes = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class TeachingAssignmentChange(models.Model):
    class Action(models.TextChoices):
        CREATED = "created", "Creación"
        REVOKED = "revoked", "Revocación"

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    assignment = models.ForeignKey(TeachingAssignment, on_delete=models.PROTECT)
    action = models.CharField(max_length=7, choices=Action.choices)
    created_at = models.DateTimeField(auto_now_add=True)


class StudentRegistration(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    student = models.OneToOneField(Student, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "request_id"],
                name="club_unique_student_registration_request",
            ),
        ]


class StudentChange(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    student = models.ForeignKey(Student, on_delete=models.PROTECT)
    changes = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class Notice(models.Model):
    class Scope(models.TextChoices):
        GENERAL = "general", "General"
        GROUP = "group", "Grupo"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField(editable=False)
    scope = models.CharField(max_length=7, choices=Scope.choices)
    group = models.ForeignKey(TrainingGroup, on_delete=models.PROTECT, null=True, blank=True)
    title = models.CharField(max_length=120)
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True, editable=False)
    withdrawn_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="notices_withdrawn", editable=False,
    )
    withdrawal_reason = models.CharField(max_length=300, blank=True, default="", db_default="", editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["author", "request_id"], name="club_notice_unique_request"),
            models.CheckConstraint(
                condition=models.Q(scope="general", group__isnull=True)
                | models.Q(scope="group", group__isnull=False),
                name="club_notice_scope_group",
            ),
            models.CheckConstraint(
                condition=models.Q(withdrawn_at__isnull=True, withdrawn_by__isnull=True, withdrawal_reason="")
                | models.Q(withdrawn_at__isnull=False, withdrawn_by__isnull=False),
                name="club_notice_withdrawal_complete",
            ),
            models.CheckConstraint(
                condition=models.Q(withdrawn_at__isnull=True) | models.Q(withdrawn_at__gte=models.F("created_at")),
                name="club_notice_withdrawal_order",
            ),
        ]
