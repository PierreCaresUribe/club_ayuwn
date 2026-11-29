"""Idempotent ordinary issuance entry point for a future scheduled job."""
import json
from django.core.management.base import BaseCommand, CommandError
from accounts.models import User, UserRole
from club.monthly_batch import emit_batch
from club.monthly_charges import billing_now
from club.tariff_views import MonthField
from config.time_display import club_timezone
from django.utils import timezone
from rest_framework.exceptions import APIException


class Command(BaseCommand):
    help='Simula o emite mensualidades ordinarias faltantes; no calcula ingresos parciales ni mueve dinero.'

    def add_arguments(self, parser):
        parser.add_argument('--actor',required=True)
        parser.add_argument('--month')
        parser.add_argument('--due-day',type=int,default=5)
        parser.add_argument('--apply',action='store_true',help='Emite; sin esta opción solo simula.')

    def handle(self,*args,**options):
        actor=User.objects.filter(username=options['actor'],is_active=True,role=UserRole.SUPER_ADMIN).first()
        if actor is None:raise CommandError('El responsable debe ser una cuenta activa de Administración.')
        if not 1<=options['due_day']<=31:raise CommandError('Día de vencimiento inválido.')
        try:month=MonthField().run_validation(options['month'] or timezone.localdate(billing_now(),club_timezone()).strftime('%Y-%m'))
        except APIException:raise CommandError('Mes inválido.') from None
        result=emit_batch(actor,month,options['due_day'],apply=options['apply'])
        self.stdout.write(json.dumps(result))
        if result['failed']:raise CommandError('Algunas cuotas requieren revisión; no se revirtieron las emitidas correctamente.')
