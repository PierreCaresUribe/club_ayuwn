"""Primitivas de activación; todavía no conectadas al alta ni a una API pública.

La verificación comprueba una instantánea del estado. Al integrarla, el servicio
debe bloquear el registro y guardar consumo/intentos en una transacción. Esta
función por sí sola no garantiza consumo único entre solicitudes concurrentes.
"""

from datetime import datetime, timedelta
from secrets import choice

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables


CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 12
MAX_CODE_INPUT_LENGTH = 64


def activation_attempt_limit():
    limit = settings.ACCOUNT_ACTIVATION_MAX_ATTEMPTS
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 32767:
        raise ImproperlyConfigured("El límite de intentos de activación debe ser un entero entre 1 y 32767.")
    return limit


def activation_expires_at():
    lifetime = settings.ACCOUNT_ACTIVATION_CODE_TTL
    if not isinstance(lifetime, timedelta) or lifetime <= timedelta(0):
        raise ImproperlyConfigured("La duración del código de activación debe ser positiva.")
    return timezone.now() + lifetime


@sensitive_variables()
def normalize_activation_code(value):
    if not isinstance(value, str) or len(value) > MAX_CODE_INPUT_LENGTH:
        return None
    normalized = value.strip().replace("-", "").replace(" ", "").upper()
    if len(normalized) != CODE_LENGTH or any(char not in CODE_ALPHABET for char in normalized):
        return None
    return normalized


@sensitive_variables()
def generate_activation_code():
    code = "".join(choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(code[index:index + 4] for index in range(0, CODE_LENGTH, 4))


@sensitive_variables()
def hash_activation_code(code):
    normalized = normalize_activation_code(code)
    if normalized is None:
        raise ValueError("Código de activación con formato inválido.")
    return make_password(normalized)


@sensitive_variables()
def verify_activation_code(
    code, encoded_code, *, expires_at, failed_attempts, max_attempts,
    consumed_at=None, revoked_at=None,
):
    """Solo recibe estado confiable del servidor, nunca fechas del cliente."""
    if consumed_at is not None or revoked_at is not None:
        return False
    if not isinstance(encoded_code, str) or not encoded_code:
        return False
    if (
        isinstance(failed_attempts, bool)
        or not isinstance(failed_attempts, int)
        or isinstance(max_attempts, bool)
        or not isinstance(max_attempts, int)
        or failed_attempts < 0
        or max_attempts < 1
        or failed_attempts >= max_attempts
    ):
        return False
    if not isinstance(expires_at, datetime) or not timezone.is_aware(expires_at) or expires_at <= timezone.now():
        return False
    normalized = normalize_activation_code(code)
    if normalized is None:
        return False
    return check_password(normalized, encoded_code)
