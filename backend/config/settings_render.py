"""Perfil de demostración remota. Sin fallback a la base ni al .env del PC."""
from .settings import *  # noqa: F403
from .render_environment import render_environment

globals().update(render_environment(os.environ))

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *MIDDLEWARE[1:],
]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# Render termina TLS en su proxy; confirmar HTTPS y cabeceras al desplegar.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 3600
# No solicitar preload ni extender a subdominios durante esta demostración.
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_HTTPONLY = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# Only for this public Render service, behind its Cloudflare/private ingress.
# Do not reuse this trust boundary on a directly reachable server.
TRUST_RENDER_EDGE_CLIENT_IP = True
# The callable validates the edge address and falls back to the socket peer.
AXES_IPWARE_META_PRECEDENCE_ORDER = ("REMOTE_ADDR",)
DATA_UPLOAD_MAX_MEMORY_SIZE = 64 * 1024
