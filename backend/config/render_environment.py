"""Configuración de nube validada sin conectar a Neon ni leer archivos locales."""
from urllib.parse import parse_qs, unquote, urlsplit
import re

import certifi

from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables


@sensitive_variables()
def render_environment(environ):
    secret = environ.get("DJANGO_SECRET_KEY", "")
    jwt_key = environ.get("JWT_SIGNING_KEY", "")
    if len(secret) < 50 or len(set(secret)) < 5 or secret.startswith("django-insecure-"):
        raise ImproperlyConfigured("Configura una clave Django nueva, aleatoria y de al menos 50 caracteres.")
    if len(jwt_key.encode("utf-8")) < 32 or jwt_key == secret:
        raise ImproperlyConfigured("Configura una clave JWT independiente de al menos 32 bytes.")
    hostname = environ.get("RENDER_EXTERNAL_HOSTNAME", "")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.onrender\.com", hostname):
        raise ImproperlyConfigured("Falta el nombre público del servicio Render.")
    web_origin = environ.get("CLUB_WEB_ORIGIN", "")
    if web_origin and not re.fullmatch(
        r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.onrender\.com", web_origin
    ):
        raise ImproperlyConfigured("Configura el origen HTTPS exacto del portal Render, sin rutas ni comodines.")
    try:
        parts = urlsplit(environ.get("DATABASE_URL", ""))
        options = parse_qs(parts.query, strict_parsing=True)
        valid = (
            parts.scheme in {"postgres", "postgresql"}
            and parts.hostname and parts.hostname.endswith(".neon.tech")
            and re.fullmatch(r"[a-z0-9.-]+", parts.hostname)
            and "-pooler." not in parts.hostname
            and parts.port in (None, 5432)
            and parts.username and parts.password and not parts.fragment
            and parts.path.startswith("/") and len(parts.path) > 1
            and "/" not in unquote(parts.path[1:])
            and set(options) <= {"sslmode", "channel_binding"}
            and all(len(values) == 1 for values in options.values())
            and options.get("sslmode", ["verify-full"])[0] in {"require", "verify-full"}
            and options.get("channel_binding", ["require"])[0] == "require"
        )
        if not valid:
            raise ValueError
        database = {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": parts.hostname, "PORT": "5432",
            "NAME": unquote(parts.path[1:]), "USER": unquote(parts.username),
            "PASSWORD": unquote(parts.password),
            "CONN_MAX_AGE": 0, "CONN_HEALTH_CHECKS": True,
            "DISABLE_SERVER_SIDE_CURSORS": True,
            "OPTIONS": {
                "sslmode": "verify-full", "sslrootcert": certifi.where(),
                "channel_binding": "require", "connect_timeout": 10,
            },
        }
    except (ValueError, TypeError):
        # Never echo a URL, username, password or URL parser exception.
        raise ImproperlyConfigured("Configura la URL directa de PostgreSQL de Neon, sin opciones que reduzcan TLS.") from None
    return {
        "DEBUG": False, "SECRET_KEY": secret, "JWT_SIGNING_KEY": jwt_key,
        "ALLOWED_HOSTS": [hostname], "DATABASES": {"default": database},
        "CSRF_TRUSTED_ORIGINS": [f"https://{hostname}"],
        "ACCOUNT_ACTIVATION_URL": f"https://{hostname}/activar/",
        "SECURE_SSL_HOST": hostname,
        "CORS_ALLOWED_ORIGINS": [web_origin] if web_origin else [],
    }
