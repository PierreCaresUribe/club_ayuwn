"""Idempotent ordinary issuance entry point for a future scheduled job."""
import json
from uuid import UUID, uuid5
from django.core.management.base import BaseCommand, CommandError
from accounts.models import User, UserRole
from club.models import Student
from club.monthly_charges import billing_now, issue_charge, preview_charge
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
        if actor is None:raise CommandError('El responsable debe ser un Súper Admin activo.')
        if not 1<=options['due_day']<=31:raise CommandError('Día de vencimiento inválido.')
        try:month=MonthField().run_validation(options['month'] or timezone.localdate(billing_now(),club_timezone()).strftime('%Y-%m'))
        except APIException:raise CommandError('Mes inválido.') from None
        result={'mode':'apply' if options['apply'] else 'simulation','issued':0,'eligible':0,'existing':0,'review':0,'failed':0}
        ids=Student.objects.filter(enrollments__status='habilitada').order_by('pk').values_list('pk',flat=True).distinct()
        for student_id in ids.iterator():
            try:
                preview=preview_charge(actor,student_id,month,options['due_day'])
                if preview.get('existing') is not None:result['existing']+=1;continue
                if not preview['can_issue']:result['review']+=1;continue
                result['eligible']+=1
                if options['apply']:
                    request=uuid5(UUID('b5aa6255-674d-44fd-bfb4-572607e56c25'),f'ordinary-v2:{student_id}:{month.isoformat()}')
                    issue_charge(actor,student_id,{'preview_token':preview['preview_token'],'request_id':request})
                    result['issued']+=1
            except APIException:result['failed']+=1
        self.stdout.write(json.dumps(result))
        if result['failed']:raise CommandError('Algunas cuotas requieren revisión; no se revirtieron las emitidas correctamente.')
