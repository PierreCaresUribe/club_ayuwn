"""Página sin consultas de identidad ni consumo por GET."""
from secrets import token_urlsafe

from django.conf import settings
from django.shortcuts import render
from django.views.decorators.http import require_GET


@require_GET
def activation_page(request):
    nonce = token_urlsafe(24)
    response = render(request, "accounts/activate.html", {
        "nonce": nonce, "password_max_length": settings.PASSWORD_MAX_LENGTH,
    })
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response["Content-Security-Policy"] = (
        f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'"
    )
    return response
