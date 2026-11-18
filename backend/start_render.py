"""Arranque exclusivo de Render: migraciones serializadas y Gunicorn en Linux."""
import os
import sys
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_render")
if os.environ["DJANGO_SETTINGS_MODULE"] != "config.settings_render":
    raise RuntimeError("Render requires its dedicated settings profile")

import django
django.setup()

from django.core.management import call_command
from django.db import connection

if sys.platform == "win32":
    raise RuntimeError("This entry point runs on Render Linux, not on the development PC")

with connection.cursor() as cursor:
    cursor.execute("SELECT pg_advisory_lock(%s)", [792420180511])
try:
    call_command("check", deploy=True, fail_level="ERROR")
    call_command("migrate", interactive=False)
    call_command("initialize_render_admin")
finally:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_unlock(%s)", [792420180511])
    connection.close()

os.execvp("gunicorn", ["gunicorn", "config.wsgi:application", "--config", "gunicorn_render.py"])
