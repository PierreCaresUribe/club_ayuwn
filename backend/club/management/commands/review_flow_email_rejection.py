"""Operator-only legacy Sandbox recovery, with explicit external evidence."""
import hashlib
import json
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException

from accounts.models import User, UserRole
from club.flow_payments import review_legacy_email_rejection
from club.models import FlowOrder


class Command(BaseCommand):
    help = 'Simula una revisión del rechazo de correo antiguo; --apply exige confirmar ausencia en Flow.'

    def add_arguments(self, parser):
        parser.add_argument('--actor', required=True)
        parser.add_argument('--order-id', required=True, type=UUID)
        parser.add_argument('--evidence', required=True)
        parser.add_argument('--confirmed-no-order-in-panel', action='store_true')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        actor = User.objects.filter(username=options['actor'], is_active=True, role=UserRole.SUPER_ADMIN).first()
        if actor is None:
            raise CommandError('El responsable debe ser una cuenta activa de Administración.')
        if options['apply'] and not options['confirmed_no_order_in_panel']:
            raise CommandError('Antes de aplicar, verifica externamente que Flow no muestra la orden.')
        try:
            raw = Path(options['evidence']).read_bytes()
            evidence = json.loads(raw)
            if not (evidence['environment'] == 'sandbox' and evidence['http_status'] == 400 and
                    evidence['flow_code'] == '1620' and evidence['app_ledger_modified'] is False and
                    evidence['payment_sent'] is False and
                    evidence['safe_message'] == 'The userEmail: [oculto] is not valid.'):
                raise ValueError
            with transaction.atomic():
                order = review_legacy_email_rejection(actor, options['order_id'], hashlib.sha256(raw).hexdigest())
                result = {'mode': 'apply' if options['apply'] else 'simulation',
                          'order_id': str(order.pk), 'state': order.state, 'money_moved': False}
                if not options['apply']:
                    transaction.set_rollback(True)
        except (OSError, ValueError, KeyError, TypeError, FlowOrder.DoesNotExist, APIException):
            raise CommandError('No se pudo revisar el intento con esa evidencia y estado.') from None
        self.stdout.write(json.dumps(result))
