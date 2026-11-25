"""Private server-side OAuth diagnostic; no database or notifications."""
import json

from django.core.management.base import BaseCommand, CommandError

from club.firebase_client import FirebaseClient, FirebaseError


class Command(BaseCommand):
    help = 'Comprueba autenticación Firebase sin enviar mensajes ni acceder a PostgreSQL.'
    requires_system_checks = []

    def handle(self, *args, **options):
        try:
            result = FirebaseClient.from_settings().check_credentials()
        except FirebaseError as error:
            raise CommandError('Firebase: '+error.code) from None
        self.stdout.write(json.dumps(result))
