"""Explicit loopback-only university profile with an independent local database."""
from .settings import *  # noqa: F403
from .demo_environment import demo_environment

globals().update(demo_environment(os.environ))
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware', *MIDDLEWARE[1:]]
STATIC_ROOT = BASE_DIR/'staticfiles'
STORAGES = {'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'}}
DATA_UPLOAD_MAX_MEMORY_SIZE = 64 * 1024
