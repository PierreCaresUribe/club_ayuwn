"""Private administrative profile fields and human duplicate review."""
import json
from django.db import connection
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from rest_framework.exceptions import APIException
from .identity_validation import name_key, normalize_phone, normalize_run
from .models import Student


PROFILE_FIELDS = ("birth_date", "contact_phone", "address", "run")


def command_digest(data):
    canonical = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False, default=str)
    return salted_hmac("club-private-command-v1", canonical, algorithm="sha256").hexdigest()


def lock_identity_writes():
    # Serialize identity checks across writers; name/date are not unique identity.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [792420180514])


class RunField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=32, allow_null=True, allow_blank=True, **kwargs)

    def run_validation(self, data=serializers.empty):
        value = super().run_validation(data)
        if value is serializers.empty:
            return value
        try:
            return normalize_run(value)
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from None


class IdentityFieldsMixin(serializers.Serializer):
    birth_date = serializers.DateField(required=False)
    contact_phone = serializers.CharField(required=False, max_length=64)
    address = serializers.CharField(required=False, max_length=250, allow_blank=True)
    run = RunField(required=False)
    duplicate_review_reason = serializers.CharField(required=False, max_length=300, allow_blank=True)

    def validate_birth_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("La fecha de nacimiento no puede ser futura.")
        return value

    def validate_contact_phone(self, value):
        try:
            return normalize_phone(value)
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from None

    def validate_display_name(self, value):
        value = ' '.join(value.split())
        if len(value.split()) < 2:
            raise serializers.ValidationError("Escribe nombre y apellidos.")
        return value


def profile_values(data, student=None):
    profile = {field: data.get(field, getattr(student, field) if student else (None if field in ("birth_date", "run") else "")) for field in PROFILE_FIELDS}
    errors = {}
    if profile["birth_date"] is None:
        errors["birth_date"] = "Registra la fecha de nacimiento."
    if not profile["contact_phone"]:
        errors["contact_phone"] = "Registra al menos un teléfono de contacto."
    if errors:
        raise serializers.ValidationError(errors)
    return profile


def private_profile_data(student):
    return {"profile": {field: getattr(student, field) for field in PROFILE_FIELDS},
            "profile_complete": bool(student.birth_date and student.contact_phone),
            "today": timezone.localdate().isoformat()}


class IdentityConflict(APIException):
    status_code = 409

    def __init__(self, candidates, *, run_match=False):
        # No RUN, phone or address appears in suggestions or audit messages.
        super().__init__("Revisión de identidad necesaria.")
        self.detail = {"detail": "El RUN ya está registrado en otra ficha." if run_match else "Hay posibles coincidencias. Revisa las fichas existentes antes de crear otra.",
                          "code": "run_exists" if run_match else "possible_duplicate",
                          "can_override": not run_match,
                          "candidates": [{"id": row.pk, "display_name": row.display_name,
                                          "birth_date": row.birth_date.isoformat() if row.birth_date else None} for row in candidates]}


def check_identity(name, profile, *, exclude_id=None, review_reason=""):
    rows = Student.objects.exclude(pk=exclude_id) if exclude_id else Student.objects.all()
    if profile["run"]:
        run_match = list(rows.filter(run=profile["run"])[:1])
        if run_match:
            raise IdentityConflict(run_match, run_match=True)
    matches = list(rows.filter(Q(identity_name_key=name_key(name)) | Q(identity_name_key="", display_name__iexact=name)).order_by("pk")[:10])
    if matches and not review_reason.strip():
        raise IdentityConflict(matches)
    return bool(matches)


def record_profile_changes(changes, before, after, *, reviewed=False, reason=""):
    fields = [field for field in PROFILE_FIELDS if before.get(field, None if field in ("birth_date", "run") else "") != after.get(field)]
    if fields or reviewed:
        labels = {"birth_date": "nacimiento", "contact_phone": "teléfono", "address": "domicilio", "run": "RUN"}
        changes["profile"] = {"before": None, "after": "Datos registrados: " + ', '.join(labels[field] for field in fields) if fields else "Coincidencias revisadas",
                              "reason": reason or "Actualización de datos administrativos"}
