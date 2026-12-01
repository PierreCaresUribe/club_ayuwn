"""An isolated university demonstration, never a cloud configuration fallback."""
from urllib.parse import urlsplit
from django.core.exceptions import ImproperlyConfigured


def demo_environment(environ):
    if environ.get('DEMO_MODE') != 'university-local' or environ.get('RENDER') == 'true':
        raise ImproperlyConfigured('El perfil local requiere DEMO_MODE=university-local.')
    forbidden = ('DATABASE_URL', 'DATABASE_MIGRATION_URL', 'FLOW_API_KEY', 'FLOW_SECRET_KEY',
        'FLOW_PRODUCTION_API_KEY', 'FLOW_PRODUCTION_SECRET_KEY', 'GOOGLE_APPLICATION_CREDENTIALS',
        'FIREBASE_PROJECT_ID', 'MONTHLY_JOB_SECRET', 'NOTICE_PUSH_JOB_SECRET')
    if any(environ.get(name) for name in forbidden):
        raise ImproperlyConfigured('La entrega local no acepta conexiones ni secretos de la nube.')
    for name in ('DJANGO_SECRET_KEY', 'JWT_SIGNING_KEY', 'DB_PASSWORD'):
        value = environ.get(name, '')
        if len(value) < 32 or len(set(value)) < 8:
            raise ImproperlyConfigured('Genera los secretos locales con el iniciador de la entrega.')
    if environ['DJANGO_SECRET_KEY'] == environ['JWT_SIGNING_KEY']:
        raise ImproperlyConfigured('Las claves locales deben ser independientes.')
    role = environ.get('DB_USER', 'club_demo_app')
    if role not in ('club_demo_app', 'club_demo_owner'):
        raise ImproperlyConfigured('El usuario de la base local no corresponde a esta entrega.')
    if environ.get('DB_HOST', 'db') != 'db' or environ.get('DB_NAME', 'club_ayuwn_demo') != 'club_ayuwn_demo':
        raise ImproperlyConfigured('El perfil solo puede usar su PostgreSQL interno de Docker.')
    origin = environ.get('DEMO_PUBLIC_ORIGIN', 'http://127.0.0.1:8787')
    try:
        url = urlsplit(origin)
        if (url.scheme != 'http' or url.hostname not in ('127.0.0.1', 'localhost')
                or not url.port or not 1024 <= url.port <= 65535
                or url.username or url.password or url.path or url.query or url.fragment):
            raise ValueError
    except ValueError:
        raise ImproperlyConfigured('La web local debe usar una dirección de bucle local con puerto.') from None
    return {
        'LOCAL_DEMO': True, 'DEBUG': False,
        'SECRET_KEY': environ['DJANGO_SECRET_KEY'], 'JWT_SIGNING_KEY': environ['JWT_SIGNING_KEY'],
        'ALLOWED_HOSTS': ['127.0.0.1', 'localhost'],
        'DATABASES': {'default': {
            'ENGINE': 'django.db.backends.postgresql', 'HOST': 'db', 'PORT': '5432',
            'NAME': 'club_ayuwn_demo', 'USER': role, 'PASSWORD': environ['DB_PASSWORD'],
            'CONN_MAX_AGE': 0, 'CONN_HEALTH_CHECKS': True,
            'DISABLE_SERVER_SIDE_CURSORS': True, 'OPTIONS': {'connect_timeout': 10},
        }},
        'ACCOUNT_ACTIVATION_URL': origin+'/activar/',
        'CSRF_TRUSTED_ORIGINS': [origin], 'CORS_ALLOWED_ORIGINS': [],
        'SECURE_SSL_REDIRECT': False, 'SECURE_PROXY_SSL_HEADER': None,
        'SESSION_COOKIE_SECURE': False, 'SESSION_COOKIE_HTTPONLY': True,
        'SESSION_COOKIE_SAMESITE': 'Lax', 'CSRF_COOKIE_SECURE': False,
        'TRUST_RENDER_EDGE_CLIENT_IP': False, 'SECURE_CONTENT_TYPE_NOSNIFF': True,
        'MONTHLY_JOB_ENABLED': False, 'FLOW_RECHECK_JOB_ENABLED': False,
        'FLOW_ENABLED': False, 'FLOW_PRODUCTION_ENABLED': False, 'NOTICE_PUSH_ENABLED': False,
        'FLOW_API_KEY': '', 'FLOW_SECRET_KEY': '', 'FLOW_PRODUCTION_API_KEY': '',
        'FLOW_PRODUCTION_SECRET_KEY': '', 'FIREBASE_PROJECT_ID': '', 'GOOGLE_APPLICATION_CREDENTIALS': '',
    }
