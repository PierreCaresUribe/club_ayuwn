"""Ventana por IP desde su primera solicitud; reloj del servidor, estado en PG.

La vista resuelve la dirección mediante client_address, compartida con Axes.
Diez solicitudes por 15 minutos es un parámetro del prototipo.
Se eliminan contadores sin actividad de más de 24 horas al recibir tráfico.
"""
from datetime import timedelta
from ipaddress import ip_address
from math import ceil

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import ActivationRequestLimit


@transaction.atomic(durable=True)
def consume_activation_request(remote_addr, *, purpose='activation'):
    if purpose not in ('activation','recovery'): raise ValueError('Invalid request limit purpose')
    try:
        address = str(ip_address(remote_addr))
    except (ValueError, TypeError):
        address = "unknown"
    key = salted_hmac(purpose+"-request-v1", address, algorithm="sha256").hexdigest()
    now = timezone.now()
    window = settings.ACCOUNT_ACTIVATION_REQUEST_WINDOW if purpose=='activation' else settings.ACCOUNT_RECOVERY_REQUEST_WINDOW
    limit = settings.ACCOUNT_ACTIVATION_REQUEST_LIMIT if purpose=='activation' else settings.ACCOUNT_RECOVERY_REQUEST_LIMIT
    if limit < 1 or not timedelta(0) < window <= timedelta(hours=24):
        raise ValueError("Invalid activation request limit configuration")
    ActivationRequestLimit.objects.filter(window_start__lt=now - timedelta(days=1)).delete()
    ActivationRequestLimit.objects.get_or_create(key=key, defaults={"window_start": now})
    counter = ActivationRequestLimit.objects.select_for_update().get(pk=key)
    # Read again after waiting on a lock; no client clock is accepted.
    now = timezone.now()
    if now >= counter.window_start + window:
        counter.window_start = now
        counter.requests = 0
    if counter.requests >= limit:
        return max(1, ceil((counter.window_start + window - now).total_seconds()))
    counter.requests += 1
    counter.save(update_fields=["requests", "window_start"])
    return 0
