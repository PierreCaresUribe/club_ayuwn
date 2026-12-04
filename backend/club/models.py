import uuid

from django.conf import settings
from django.contrib.postgres.functions import RandomUUID
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import BigIntegerRangeField, DateTimeRangeField, RangeOperators
from django.db import models
from django.utils import timezone
from .identity_validation import name_key
from .notice_push_models import NoticePushDelivery  # noqa: F401
from .notice_read_models import NoticeRead  # noqa: F401


class TrainingGroup(models.Model):
    name = models.CharField(max_length=120)


class StudentCategory(models.TextChoices):
    INICIO = "INICIO", "Inicio"
    INTERMEDIO = "INTERMEDIO", "Intermedio"
    PREPARACION = "PREPARACION", "Preparación"
    FEDERADA = "FEDERADA", "Federada"


class Student(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, db_default=RandomUUID(), unique=True, editable=False)
    revision = models.PositiveIntegerField(default=0, editable=False)
    display_name = models.CharField(max_length=150)
    identity_name_key = models.CharField(max_length=450, default="", db_default="", editable=False, db_index=True)
    birth_date = models.DateField(null=True, blank=True)
    contact_phone = models.CharField(max_length=16, default="", db_default="", blank=True)
    address = models.CharField(max_length=250, default="", db_default="", blank=True)
    address_mode = models.CharField(max_length=8, choices=[('none','Sin domicilio'),
        ('guardian','Del apoderado principal'), ('custom','Domicilio diferente')], default='none', db_default='none')
    run = models.CharField(max_length=10, null=True, blank=True)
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
            models.CheckConstraint(condition=models.Q(address_mode__in=['none','guardian','custom']), name='club_student_address_mode'),
            models.UniqueConstraint(fields=["run"], condition=models.Q(run__isnull=False), name="club_student_run_unique"),
            models.CheckConstraint(condition=models.Q(run__isnull=True) | models.Q(run__regex=r"^[1-9][0-9]{0,7}-[0-9K]$"),
                                   name="club_student_run_canonical"),
            models.CheckConstraint(
                condition=models.Q(category__isnull=True) | models.Q(category__in=StudentCategory.values),
                name="club_student_valid_category",
            ),
        ]

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if fields is None or "display_name" in fields:
            self.identity_name_key = name_key(self.display_name)
            if fields is not None:
                kwargs["update_fields"] = set(fields) | {"identity_name_key"}
        return super().save(*args, **kwargs)


class StudentAccount(models.Model):
    """Permanent, audited link; access is managed on the user account."""
    student = models.OneToOneField(Student, on_delete=models.PROTECT, related_name='student_account')
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='student_account')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='student_accounts_created')
    created_at = models.DateTimeField(auto_now_add=True)


class EnrollmentStatus(models.TextChoices):
    ENABLED = "habilitada", "Habilitada"
    SUSPENDED = "suspendida", "Suspendida"
    FINALIZED = "finalizada", "Finalizada"


class Enrollment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=10, choices=EnrollmentStatus.choices, default=EnrollmentStatus.ENABLED)
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["student"], condition=~models.Q(status="finalizada"),
                                    name="club_one_open_enrollment"),
            models.CheckConstraint(condition=models.Q(status__in=EnrollmentStatus.values),
                                   name="club_enrollment_valid_status"),
            models.CheckConstraint(
                condition=(models.Q(status="finalizada", ends_at__gte=models.F("starts_at"))
                           & models.Q(ends_at__isnull=False))
                | models.Q(status__in=["habilitada", "suspendida"], ends_at__isnull=True),
                name="club_enrollment_valid_period",
            ),
        ]


class StudentGroupPeriod(models.Model):
    class Origin(models.TextChoices):
        INITIALIZATION = "initialization", "Inicialización del prototipo"
        REGISTRATION = "registration", "Alta"
        TRANSFER = "transfer", "Traslado"
        REENTRY = "reentry", "Reingreso"

    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="group_periods")
    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT, related_name="group_periods")
    group = models.ForeignKey(TrainingGroup, on_delete=models.PROTECT, related_name="student_periods")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    origin = models.CharField(max_length=14, choices=Origin.choices)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="opened_student_group_periods")
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="closed_student_group_periods")
    start_reason = models.CharField(max_length=300)
    end_reason = models.CharField(max_length=300, default="", blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["student"], condition=models.Q(ends_at__isnull=True), name="club_one_open_group_period"),
            models.CheckConstraint(condition=models.Q(ends_at__isnull=True) | models.Q(ends_at__gte=models.F("starts_at")), name="club_group_period_dates"),
            models.CheckConstraint(condition=models.Q(origin="initialization", opened_by__isnull=True)
                | models.Q(origin__in=["registration", "transfer", "reentry"], opened_by__isnull=False), name="club_group_period_author"),
            models.CheckConstraint(condition=~models.Q(start_reason=""), name="club_group_period_reason"),
            models.CheckConstraint(condition=models.Q(ends_at__isnull=True, closed_by__isnull=True, end_reason="")
                | (models.Q(ends_at__isnull=False, closed_by__isnull=False) & ~models.Q(end_reason="")), name="club_group_period_closure"),
            # Both expressions are built-in range types: no btree_gist extension.
            ExclusionConstraint(name="club_group_period_no_overlap", expressions=[
                (models.Func(models.F("student_id"), models.F("student_id"), models.Value("[]"), function="INT8RANGE", output_field=BigIntegerRangeField()), RangeOperators.OVERLAPS),
                (models.Func(models.F("starts_at"), models.F("ends_at"), models.Value("[)"), function="TSTZRANGE", output_field=DateTimeRangeField()), RangeOperators.OVERLAPS),
            ]),
        ]


class EnrollmentChange(models.Model):
    class Origin(models.TextChoices):
        REGISTRATION = "registration", "Alta"
        INITIALIZATION = "initialization", "Inicialización del prototipo"
        WITHDRAWAL = "withdrawal", "Retiro"
        REENTRY = "reentry", "Reingreso"

    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT, related_name="changes")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    before_status = models.CharField(max_length=10, choices=EnrollmentStatus.choices, null=True)
    after_status = models.CharField(max_length=10, choices=EnrollmentStatus.choices)
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=300)
    origin = models.CharField(max_length=14, choices=Origin.choices)
    request_id = models.UUIDField(null=True, editable=False)
    request_revision = models.PositiveIntegerField(null=True, editable=False)
    command_digest = models.CharField(max_length=64, default="", db_default="", editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(origin__in=["registration", "withdrawal", "reentry"], actor__isnull=False)
                | models.Q(origin="initialization", actor__isnull=True),
                name="club_enrollment_change_actor",
            ),
            models.UniqueConstraint(fields=["actor", "request_id"], condition=models.Q(request_id__isnull=False),
                                    name="club_unique_enrollment_command"),
            models.CheckConstraint(
                condition=models.Q(origin__in=["withdrawal", "reentry"], request_id__isnull=False, request_revision__isnull=False)
                | models.Q(origin__in=["registration", "initialization"], request_id__isnull=True, request_revision__isnull=True),
                name="club_enrollment_change_command",
            ),
            models.CheckConstraint(condition=~models.Q(reason=""), name="club_enrollment_change_reason"),
            models.CheckConstraint(condition=models.Q(before_status__isnull=True) | models.Q(before_status__in=EnrollmentStatus.values),
                                   name="club_enrollment_change_before"),
            models.CheckConstraint(condition=models.Q(after_status__in=EnrollmentStatus.values),
                                   name="club_enrollment_change_after"),
        ]


class ReentryConfirmation(models.Model):
    enrollment = models.OneToOneField(Enrollment, on_delete=models.PROTECT, related_name="reentry_confirmation")
    previous_enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT, related_name="confirmed_reentries")
    guardianship = models.OneToOneField("Guardianship", on_delete=models.PROTECT)
    group = models.ForeignKey(TrainingGroup, on_delete=models.PROTECT)
    category = models.CharField(max_length=11, choices=StudentCategory.choices)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="external_level_confirmations")
    confirmation_date = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="recorded_level_confirmations")
    recorded_at = models.DateTimeField(auto_now_add=True)
    source = models.CharField(max_length=8, default="external", editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(category__in=StudentCategory.values), name="club_reentry_valid_category"),
            models.CheckConstraint(condition=models.Q(source="external"), name="club_reentry_external_source"),
            models.CheckConstraint(condition=~models.Q(enrollment=models.F("previous_enrollment")), name="club_reentry_new_enrollment"),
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
    payload_digest = models.CharField(max_length=64, default="", db_default="", editable=False)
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
    is_urgent = models.BooleanField(default=False, db_default=False)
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


class TrainingSession(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Programado"
        CANCELLED = "cancelled", "Cancelado"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group = models.ForeignKey(TrainingGroup, on_delete=models.PROTECT, related_name="training_sessions")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_training_sessions")
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.SCHEDULED)
    revision = models.PositiveIntegerField(default=0)
    # Reserved for the attendance transaction; ordinary clients cannot write it.
    attendance_confirmed_at = models.DateTimeField(null=True, editable=False)
    cancelled_at = models.DateTimeField(null=True, editable=False)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="cancelled_training_sessions")
    cancellation_reason = models.CharField(max_length=300, default="", blank=True)
    cancellation_notice = models.OneToOneField(Notice, on_delete=models.PROTECT, null=True, related_name="cancelled_session")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")), name="club_session_valid_times"),
            models.UniqueConstraint(fields=["group", "starts_at", "ends_at"], condition=models.Q(status="scheduled"), name="club_session_unique_scheduled"),
            models.CheckConstraint(condition=models.Q(status="scheduled", cancelled_at__isnull=True,
                cancelled_by__isnull=True, cancellation_reason="", cancellation_notice__isnull=True)
                | (models.Q(status="cancelled", cancelled_at__isnull=False, cancelled_by__isnull=False,
                            cancellation_notice__isnull=False, attendance_confirmed_at__isnull=True)
                   & ~models.Q(cancellation_reason="")), name="club_session_cancellation_complete"),
        ]


class TrainingSessionChange(models.Model):
    session = models.ForeignKey(TrainingSession, on_delete=models.PROTECT, related_name="changes")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=9, choices=[("created", "Creación"), ("cancelled", "Cancelación")])
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    changes = models.JSONField()

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action__in=["created", "cancelled"]), name="club_session_change_action")]


class TrainingSessionCommand(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    session = models.ForeignKey(TrainingSession, on_delete=models.PROTECT, related_name="commands")
    action = models.CharField(max_length=9, choices=[("created", "Creación"), ("cancelled", "Cancelación"),
        ("confirmed", "Confirmación de asistencia"), ("corrected", "Corrección de asistencia")])
    payload_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["actor", "request_id"], name="club_session_unique_command")]


class CancellationRecipient(models.Model):
    notice = models.ForeignKey(Notice, on_delete=models.PROTECT, related_name="cancellation_recipients")
    guardian = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    student = models.ForeignKey(Student, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["notice", "guardian", "student"], name="club_cancellation_unique_recipient")]


class AttendanceStatus(models.TextChoices):
    PRESENT = "present", "Presente"
    ABSENT = "absent", "Ausente"


class AttendanceSubmission(models.Model):
    session = models.OneToOneField(TrainingSession, primary_key=True, on_delete=models.PROTECT, related_name="attendance_submission")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    confirmed_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    roster_digest = models.CharField(max_length=64)


class AttendanceRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.ForeignKey(AttendanceSubmission, on_delete=models.PROTECT, related_name="records")
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="attendance_records")
    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT)
    group_period = models.ForeignKey(StudentGroupPeriod, on_delete=models.PROTECT)
    status = models.CharField(max_length=7, choices=AttendanceStatus.choices)
    revision = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    @property
    def justification_applicable(self):
        # Future HU08 links must use this current state; history is never deleted.
        return self.status == AttendanceStatus.ABSENT

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["submission", "student"], name="club_one_attendance_per_student_session"),
            models.CheckConstraint(condition=models.Q(status__in=AttendanceStatus.values), name="club_attendance_valid_status"),
        ]


class AttendanceChange(models.Model):
    record = models.ForeignKey(AttendanceRecord, on_delete=models.PROTECT, related_name="changes")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    before_status = models.CharField(max_length=7, choices=AttendanceStatus.choices, null=True)
    after_status = models.CharField(max_length=7, choices=AttendanceStatus.choices)
    action = models.CharField(max_length=9, choices=[("confirmed", "Confirmación"), ("corrected", "Corrección")])
    reason = models.CharField(max_length=300)
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(after_status__in=AttendanceStatus.values), name="club_attendance_change_status"),
            models.CheckConstraint(condition=models.Q(action="confirmed", before_status__isnull=True)
                | (models.Q(action="corrected", before_status__in=AttendanceStatus.values)
                   & ~models.Q(before_status=models.F("after_status"))), name="club_attendance_change_transition"),
            models.CheckConstraint(condition=~models.Q(reason=""), name="club_attendance_change_reason"),
        ]


class Evaluation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="evaluations")
    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT)
    group = models.ForeignKey(TrainingGroup, on_delete=models.PROTECT)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    evaluation_date = models.DateField()
    criterion = models.CharField(max_length=150)
    grade = models.DecimalField(max_digits=3, decimal_places=1)
    revision = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(grade__gte=1, grade__lte=7), name="club_evaluation_grade_range"),
            models.CheckConstraint(condition=~models.Q(criterion=""), name="club_evaluation_criterion"),
        ]


class EvaluationChange(models.Model):
    evaluation = models.ForeignKey(Evaluation, on_delete=models.PROTECT, related_name="changes")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    before_grade = models.DecimalField(max_digits=3, decimal_places=1, null=True)
    after_grade = models.DecimalField(max_digits=3, decimal_places=1)
    action = models.CharField(max_length=9, choices=[("created", "Registro"), ("corrected", "Corrección")])
    reason = models.CharField(max_length=300)
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(after_grade__gte=1, after_grade__lte=7), name="club_eval_change_after_range"),
            models.CheckConstraint(condition=models.Q(action="created", before_grade__isnull=True)
                | (models.Q(action="corrected", before_grade__isnull=False, before_grade__gte=1, before_grade__lte=7)
                   & ~models.Q(before_grade=models.F("after_grade"))), name="club_eval_change_transition"),
            models.CheckConstraint(condition=~models.Q(reason=""), name="club_eval_change_reason"),
        ]


class EvaluationCommand(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    evaluation = models.ForeignKey(Evaluation, on_delete=models.PROTECT)
    action = models.CharField(max_length=9, choices=[("created", "Registro"), ("corrected", "Corrección")])
    payload_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["actor", "request_id"], name="club_unique_evaluation_command")]


class CategoryChangeCommand(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    change = models.OneToOneField(StudentChange, on_delete=models.PROTECT)
    payload_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["actor", "request_id"], name="club_unique_category_command")]


class AbsenceNotice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="absence_notices")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    guardianship = models.ForeignKey(Guardianship, on_delete=models.PROTECT)
    from_date = models.DateField()
    to_date = models.DateField()
    reason = models.CharField(max_length=300, default="", blank=True)
    source = models.CharField(max_length=3, default="app", editable=False)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(to_date__gte=models.F("from_date")), name="club_absence_valid_dates"),
            models.CheckConstraint(condition=models.Q(source="app"), name="club_absence_app_source"),
            models.UniqueConstraint(fields=["author", "request_id"], name="club_absence_unique_request"),
            models.UniqueConstraint(fields=["author", "student", "from_date", "to_date"], name="club_absence_unique_period"),
        ]
        indexes = [models.Index(fields=["student", "from_date", "to_date"], name="club_absence_student_dates")]


class AbsenceNoticeEvent(models.Model):
    notice = models.OneToOneField(AbsenceNotice, on_delete=models.PROTECT, related_name="registration_event")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=10, default="registered", editable=False)
    effective_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action="registered"), name="club_absence_event_action")]


class MonthlyTariff(models.Model):
    """Configuration for exactly one calendar month; never an issued debt."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    month = models.DateField()
    group = models.ForeignKey(TrainingGroup, null=True, on_delete=models.PROTECT)
    student = models.ForeignKey(Student, null=True, on_delete=models.PROTECT)
    # NULL is a removed individual override; zero is an active full scholarship.
    amount = models.PositiveIntegerField(null=True)
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(month__day=1), name="club_tariff_month_start"),
            models.CheckConstraint(condition=(models.Q(group__isnull=False, student__isnull=True, amount__gt=0)
                & models.Q(amount__isnull=False)) | models.Q(group__isnull=True, student__isnull=False), name="club_tariff_target_amount"),
            models.CheckConstraint(condition=models.Q(amount__isnull=True) | models.Q(amount__gte=0, amount__lte=2147483647), name="club_tariff_clp_range"),
            models.CheckConstraint(condition=models.Q(revision__gte=1), name="club_tariff_revision"),
            models.UniqueConstraint(fields=["group", "month"], name="club_tariff_group_month"),
            models.UniqueConstraint(fields=["student", "month"], name="club_tariff_student_month"),
        ]


class TariffChange(models.Model):
    tariff = models.ForeignKey(MonthlyTariff, on_delete=models.PROTECT, related_name="changes")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    revision = models.PositiveIntegerField()
    before_amount = models.PositiveIntegerField(null=True)
    after_amount = models.PositiveIntegerField(null=True)
    reason = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["actor", "request_id"], name="club_tariff_change_request"),
            models.UniqueConstraint(fields=["tariff", "revision"], name="club_tariff_change_revision"),
            models.CheckConstraint(condition=~models.Q(reason=""), name="club_tariff_change_reason"),
            models.CheckConstraint(condition=(models.Q(before_amount__isnull=True, after_amount__isnull=False)
                | models.Q(before_amount__isnull=False, after_amount__isnull=True)
                | (models.Q(before_amount__isnull=False, after_amount__isnull=False)
                   & ~models.Q(before_amount=models.F("after_amount")))), name="club_tariff_change_transition"),
        ]


class MonthlyCharge(models.Model):
    """Issued financial snapshot. A zero amount is non-payable, never a payment."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='monthly_charges')
    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT)
    month = models.DateField()
    group = models.ForeignKey(TrainingGroup, null=True, on_delete=models.PROTECT)
    tariff = models.ForeignKey(MonthlyTariff, on_delete=models.PROTECT)
    tariff_revision = models.PositiveIntegerField()
    base_amount = models.PositiveIntegerField()
    amount = models.PositiveIntegerField()
    covered_from = models.DateField()
    covered_days = models.PositiveSmallIntegerField()
    days_in_month = models.PositiveSmallIntegerField()
    due_day = models.PositiveSmallIntegerField()
    nominal_due_date = models.DateField()
    due_date = models.DateField()
    snapshot = models.JSONField()
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    issued_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    correction_of = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='replacement')
    correction_reason = models.CharField(max_length=300, blank=True, default='', db_default='')
    correction_root = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='correction_versions')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['student','month'], condition=models.Q(correction_of__isnull=True), name='club_charge_student_month'),
            models.CheckConstraint(condition=(models.Q(correction_of__isnull=True, correction_reason='') | (models.Q(correction_of__isnull=False) & ~models.Q(correction_reason=''))), name='club_monthly_correction_reason'),
            models.UniqueConstraint(fields=['issued_by','request_id'], name='club_charge_issue_request'),
            models.CheckConstraint(condition=models.Q(month__day=1), name='club_charge_month_start'),
            models.CheckConstraint(condition=models.Q(amount__gte=0, amount__lte=models.F('base_amount'), base_amount__lte=2147483647), name='club_charge_amount'),
            models.CheckConstraint(condition=models.Q(covered_days__gte=1, covered_days__lte=models.F('days_in_month'), days_in_month__gte=28, days_in_month__lte=31), name='club_charge_days'),
            models.CheckConstraint(condition=models.Q(covered_from__gte=models.F('month')), name='club_charge_covered_start'),
            models.CheckConstraint(condition=models.Q(due_day__gte=1, due_day__lte=31, due_date__gte=models.F('nominal_due_date'), nominal_due_date__gte=models.F('month')), name='club_charge_due'),
        ]


class MonthlyChargeEvent(models.Model):
    charge = models.OneToOneField(MonthlyCharge, on_delete=models.PROTECT, related_name='issue_event')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=6, default='issued', editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action='issued'), name='club_charge_event_issued')]


class ExtraordinaryCharge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='extraordinary_charges')
    concept = models.CharField(max_length=120)
    concept_key = models.CharField(max_length=360, editable=False)
    purpose = models.CharField(max_length=5, choices=[('entry','Ingreso parcial'),('other','Otro concepto'),('demo','Demostración real $351')])
    period = models.DateField()
    amount = models.PositiveIntegerField()
    reason = models.CharField(max_length=300)
    timing = models.CharField(max_length=10, choices=[('immediate','Inmediato'),('next_month','Mes siguiente')])
    collection_month = models.DateField()
    due_date = models.DateField()
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    issued_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    correction_of = models.OneToOneField('self', null=True, blank=True, on_delete=models.PROTECT, related_name='replacement')
    correction_reason = models.CharField(max_length=300, blank=True, default='', db_default='')
    correction_root = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT, related_name='correction_versions')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['issued_by','request_id'], name='club_extra_charge_request'),
            models.UniqueConstraint(fields=['student','period','concept_key'], condition=models.Q(correction_of__isnull=True), name='club_extra_charge_concept_period'),
            models.UniqueConstraint(fields=['student','period'], condition=models.Q(purpose='entry', correction_of__isnull=True), name='club_extra_charge_one_entry'),
            models.CheckConstraint(condition=(models.Q(correction_of__isnull=True, correction_reason='') | (models.Q(correction_of__isnull=False) & ~models.Q(correction_reason=''))), name='club_extra_correction_reason'),
            models.CheckConstraint(condition=models.Q(amount__gt=0,amount__lte=2147483647), name='club_extra_charge_amount'),
            models.CheckConstraint(condition=models.Q(period__day=1, collection_month__day=1, due_date__gte=models.F('collection_month')), name='club_extra_charge_dates'),
            models.CheckConstraint(condition=models.Q(timing__in=['immediate','next_month']), name='club_extra_charge_timing'),
            models.CheckConstraint(condition=models.Q(purpose__in=['entry','other','demo']), name='club_extra_charge_purpose'),
            models.CheckConstraint(condition=~models.Q(concept='') & ~models.Q(concept_key='') & ~models.Q(reason=''), name='club_extra_charge_text'),
            models.CheckConstraint(condition=~models.Q(purpose='demo') | models.Q(amount=351,timing='immediate'), name='club_extra_demo_scope'),
        ]


class ExtraordinaryChargeEvent(models.Model):
    charge = models.OneToOneField(ExtraordinaryCharge, on_delete=models.PROTECT, related_name='issue_event')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=6, default='issued', editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(action='issued'),name='club_extra_event_issued')]


class ChargeCancellation(models.Model):
    """One immutable cancellation receipt, separate from issuance and money."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    monthly_charge = models.OneToOneField(MonthlyCharge, null=True, on_delete=models.PROTECT, related_name='cancellation')
    extraordinary_charge = models.OneToOneField(ExtraordinaryCharge, null=True, on_delete=models.PROTECT, related_name='cancellation')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(models.Q(monthly_charge__isnull=False, extraordinary_charge__isnull=True) |
                models.Q(monthly_charge__isnull=True, extraordinary_charge__isnull=False)), name='club_cancel_one_charge'),
            models.CheckConstraint(condition=~models.Q(reason=''), name='club_cancel_reason'),
            models.UniqueConstraint(fields=['actor','request_id'], name='club_cancel_request'),
        ]


class FlowOrder(models.Model):
    """Durable intent; its stored environment selects all subsequent verification."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    monthly_charge = models.ForeignKey(MonthlyCharge, null=True, on_delete=models.PROTECT)
    extraordinary_charge = models.ForeignKey(ExtraordinaryCharge, null=True, on_delete=models.PROTECT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    amount = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, default='CLP')
    environment = models.CharField(max_length=10, default='sandbox')
    merchant_name = models.CharField(max_length=150, blank=True, default='')
    merchant_digest = models.CharField(max_length=64)
    payer_email = models.EmailField(max_length=254)
    callback_digest = models.CharField(max_length=64)
    state = models.CharField(max_length=10, default='creating')
    active = models.BooleanField(default=True)
    flow_id = models.PositiveBigIntegerField(null=True)
    token = models.CharField(max_length=512, null=True)
    checkout_url = models.URLField(max_length=2048, blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(models.Q(monthly_charge__isnull=False,extraordinary_charge__isnull=True) |
                models.Q(monthly_charge__isnull=True,extraordinary_charge__isnull=False)), name='club_flow_one_charge'),
            models.CheckConstraint(condition=(models.Q(amount__gte=1,amount__lte=2147483647,currency='CLP') &
                (models.Q(environment='sandbox') | models.Q(environment='production',monthly_charge__isnull=True,amount__gte=351,amount__lte=1000) & ~models.Q(merchant_name=''))),name='club_flow_amount_env'),
            models.UniqueConstraint(fields=['environment','flow_id'],name='club_flow_provider_id'),
            models.UniqueConstraint(fields=['environment','token'],name='club_flow_provider_token'),
            models.CheckConstraint(condition=models.Q(state__in=['creating','unknown','pending','review','paid','excess','rejected','cancelled']),name='club_flow_state'),
            models.UniqueConstraint(fields=['requested_by','request_id'],name='club_flow_request'),
            models.UniqueConstraint(fields=['monthly_charge'],condition=models.Q(active=True),name='club_flow_active_monthly'),
            models.UniqueConstraint(fields=['extraordinary_charge'],condition=models.Q(active=True),name='club_flow_active_extra'),
        ]


class FlowOrderEvent(models.Model):
    order = models.ForeignKey(FlowOrder, on_delete=models.PROTECT, related_name='events')
    action = models.CharField(max_length=32)
    code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class FlowRecheckRun(models.Model):
    """Durable scheduler receipt; payment truth remains in orders and credits."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mode = models.CharField(max_length=8)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    order = models.ForeignKey(FlowOrder, null=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=8, default='started')
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(mode__in=['apply','probe']), name='club_recheck_mode'),
            models.CheckConstraint(condition=(models.Q(status='started', completed_at__isnull=True, order__isnull=False) |
                models.Q(status='done', completed_at__isnull=False)), name='club_recheck_completion'),
        ]


class BankTransfer(models.Model):
    """Immutable, manually verified transfer evidence for the academic demo."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    amount = models.PositiveIntegerField()
    reference = models.CharField(max_length=100)
    reference_key = models.CharField(max_length=100)
    received_on = models.DateField()
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    verified_at = models.DateTimeField(auto_now_add=True)
    is_test = models.BooleanField(default=True, editable=False)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gte=1, amount__lte=2147483647, is_test=True), name='club_transfer_demo_amount'),
            models.UniqueConstraint(fields=['received_on', 'reference_key', 'amount'], name='club_transfer_operation'),
            models.UniqueConstraint(fields=['verified_by', 'request_id'], name='club_transfer_request'),
        ]


class BankTransferEvent(models.Model):
    transfer = models.OneToOneField(BankTransfer, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=20, default='confirmed')
    created_at = models.DateTimeField(auto_now_add=True)


class PaymentCredit(models.Model):
    """One full payment, from Flow or a verified transfer, for one issued concept."""
    order = models.OneToOneField(FlowOrder, null=True, on_delete=models.PROTECT)
    transfer = models.OneToOneField(BankTransfer, null=True, on_delete=models.PROTECT, related_name='credit')
    monthly_charge = models.OneToOneField(MonthlyCharge, null=True, on_delete=models.PROTECT, related_name='payment_credit')
    extraordinary_charge = models.OneToOneField(ExtraordinaryCharge, null=True, on_delete=models.PROTECT, related_name='payment_credit')
    amount = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(models.Q(order__isnull=False, transfer__isnull=True) |
                models.Q(order__isnull=True, transfer__isnull=False)), name='club_credit_one_source'),
            models.CheckConstraint(condition=(models.Q(monthly_charge__isnull=False,extraordinary_charge__isnull=True) |
                models.Q(monthly_charge__isnull=True,extraordinary_charge__isnull=False)),name='club_credit_one_charge'),
            models.CheckConstraint(condition=models.Q(amount__gte=1,amount__lte=2147483647),name='club_credit_amount'),
        ]


class PaymentRefund(models.Model):
    """Administrative evidence of a completed Flow refund; never initiates money movement."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(PaymentCredit, null=True, on_delete=models.PROTECT, related_name='refunds')
    excess_order = models.ForeignKey(FlowOrder, null=True, on_delete=models.PROTECT, related_name='excess_refunds')
    amount = models.PositiveIntegerField()
    reference = models.CharField(max_length=30)
    reference_key = models.CharField(max_length=30)
    environment = models.CharField(max_length=12, choices=[('sandbox','Sandbox'),('production','Producción')])
    refunded_on = models.DateField()
    reason = models.CharField(max_length=300)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gte=1,amount__lte=2147483647),name='club_refund_amount'),
            models.CheckConstraint(condition=(models.Q(payment__isnull=False, excess_order__isnull=True) |
                models.Q(payment__isnull=True, excess_order__isnull=False)), name='club_refund_one_source'),
            models.CheckConstraint(condition=~models.Q(reason=''),name='club_refund_reason'),
            models.CheckConstraint(condition=models.Q(environment__in=['sandbox','production']),name='club_refund_environment'),
            models.UniqueConstraint(fields=['environment','reference_key'],name='club_refund_reference_unique'),
            models.UniqueConstraint(fields=['recorded_by','request_id'],name='club_refund_request_unique'),
        ]


class PaymentRefundEvent(models.Model):
    refund = models.OneToOneField(PaymentRefund, on_delete=models.PROTECT, related_name='audit')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=30, default='recorded_completed')
    created_at = models.DateTimeField(auto_now_add=True)


class FlowExcessReviewEvent(models.Model):
    """Append-only administrative follow-up; never changes a payment or its credit."""
    order = models.ForeignKey(FlowOrder, on_delete=models.PROTECT, related_name='excess_reviews')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    note = models.CharField(max_length=300)
    request_id = models.UUIDField()
    payload_digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['actor','request_id'], name='club_excess_review_request'),
            models.CheckConstraint(condition=~models.Q(note=''), name='club_excess_review_note'),
        ]
