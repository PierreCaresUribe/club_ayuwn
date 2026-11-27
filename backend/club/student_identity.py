"""Private administrative profile fields and human duplicate review."""
import json
from django.db import connection
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from rest_framework.exceptions import APIException
from .identity_validation import name_key, normalize_run
from .models import Student, Guardianship


PROFILE_FIELDS = ("birth_date", "address", "address_mode", "run")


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
    # Accepted only for compatibility with previous clients; never added to
    # the student's profile. Contact information belongs to the guardian.
    contact_phone = serializers.CharField(required=False, max_length=64, allow_blank=True, write_only=True)
    address = serializers.CharField(required=False, max_length=250, allow_blank=True)
    address_mode = serializers.ChoiceField(choices=['none', 'guardian', 'custom'], required=False)
    run = RunField(required=False)
    duplicate_review_reason = serializers.CharField(required=False, max_length=300, allow_blank=True)

    def validate_birth_date(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("La fecha de nacimiento no puede ser futura.")
        return value

    def validate_contact_phone(self, value):
        return value

    def validate_display_name(self, value):
        value = ' '.join(value.split())
        if len(value.split()) < 2:
            raise serializers.ValidationError("Escribe nombre y apellidos.")
        return value


def primary_guardian(student, *, lock=False):
    if student is None:
        return None
    now = timezone.now()
    links = Guardianship.objects.filter(student=student, kind='primary', starts_at__lte=now,
        revoked_at__isnull=True, guardian__role='guardian', guardian__is_active=True).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=now)).select_related('guardian')
    if lock:
        links = links.select_for_update(of=('self', 'guardian'))
    link = links.order_by('-starts_at', '-pk').first()
    return link.guardian if link else None


def profile_values(data, student=None, *, guardian=None):
    profile = {field: data.get(field, getattr(student, field) if student else (None if field in ("birth_date", "run") else "")) for field in PROFILE_FIELDS}
    mode = data.get('address_mode')
    if mode is None:
        # Old clients may still send a typed address without a mode.
        mode = ('custom' if data['address'] else 'none') if 'address' in data else (
            student.address_mode if student else 'none')
    profile['address_mode'] = mode
    errors = {}
    if profile["birth_date"] is None:
        errors["birth_date"] = "Registra la fecha de nacimiento."
    if mode == 'guardian':
        guardian = guardian or primary_guardian(student, lock=True)
        if guardian is None or not guardian.contact_address:
            errors['address_mode'] = 'El apoderado principal no tiene domicilio registrado. Completa sus datos o elige otra opción.'
        profile['address'] = ''
    elif mode == 'none':
        profile['address'] = ''
    elif not profile['address'].strip():
        errors['address'] = 'Ingresa el domicilio diferente o elige sin domicilio.'
    if errors:
        raise serializers.ValidationError(errors)
    return profile


def private_profile_data(student):
    profile = {field: getattr(student, field) for field in PROFILE_FIELDS}
    if student.address_mode == 'guardian':
        guardian = primary_guardian(student)
        profile['address'] = guardian.contact_address if guardian else ''
    return {"profile": profile,
            "profile_complete": bool(student.birth_date),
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
        labels = {"birth_date": "nacimiento", "address": "domicilio", "address_mode": "opción de domicilio", "run": "RUN"}
        changes["profile"] = {"before": None, "after": "Datos registrados: " + ', '.join(labels[field] for field in fields) if fields else "Coincidencias revisadas",
                              "reason": reason or "Actualización de datos administrativos"}
