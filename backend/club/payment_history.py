"""Read-only payment history: current financial scope, minimal fields, no Flow calls."""
from django.db.models import Q, Subquery, OuterRef, Sum, Count
from .models import FlowOrder
from django.db.models.functions import ExtractMonth, ExtractYear
from django.shortcuts import get_object_or_404

from accounts.models import UserRole
from config.time_display import club_timezone, format_club_datetime
from .models import PaymentCredit
from .monthly_charges import financial_students


def payment_rows(user, *, private=False):
    students=financial_students(user).values('pk')
    rows=PaymentCredit.objects.filter(Q(monthly_charge__student_id__in=students) |
                                     Q(extraordinary_charge__student_id__in=students))
    fields=['id','order_id','transfer_id','amount','created_at',
        'monthly_charge__id','monthly_charge__month','monthly_charge__student__id',
        'monthly_charge__student__display_name','extraordinary_charge__id',
        'extraordinary_charge__concept','extraordinary_charge__period','extraordinary_charge__collection_month',
        'extraordinary_charge__student__id','extraordinary_charge__student__display_name',
        'transfer__id','transfer__received_on']
    if private and user.role==UserRole.SUPER_ADMIN:
        fields.append('transfer__reference')
        rows=rows.annotate(public_flow_number=Subquery(FlowOrder.objects.filter(pk=OuterRef('order_id')).values('flow_id')[:1]))
    # Select only the environment, never token, checkout URL or payer contact.
    rows=rows.annotate(payment_environment=Subquery(FlowOrder.objects.filter(pk=OuterRef('order_id')).values('environment')[:1]))
    rows=rows.annotate(refunded_total=Sum('refunds__amount',default=0),refund_count=Count('refunds'))
    return rows.select_related('monthly_charge__student','extraordinary_charge__student','transfer').only(*fields)


def payment_data(row, user, *, detail=False):
    monthly=row.monthly_charge_id is not None
    charge=row.monthly_charge if monthly else row.extraordinary_charge
    transfer=row.transfer_id is not None
    real=not transfer and row.payment_environment=='production'
    result={'id':str(row.transfer_id or row.order_id),'source':'transfer' if transfer else 'flow',
        'charge_id':str(charge.pk),'kind':'monthly' if monthly else 'extraordinary',
        'student_name':charge.student.display_name,'amount':row.amount,'currency':'CLP',
        'concept':'Mensualidad ordinaria' if monthly else charge.concept,
        'period':(charge.month if monthly else charge.period).strftime('%Y-%m'),
        'collection_month':(charge.month if monthly else charge.collection_month).strftime('%Y-%m'),
        'method_name':'Transferencia de prueba' if transfer else 'Flow real' if real else 'Flow Sandbox',
        'registered_at_display':format_club_datetime(row.created_at),
        'received_on':row.transfer.received_on.isoformat() if transfer else None,
        'registered_by_name':'Administración' if transfer else 'Flow real' if real else 'Flow Sandbox',
        'status':'paid','status_name':'Pagado · transferencia de prueba' if transfer else 'Pagado · Flow real' if real else 'Pagado en pruebas',
        'is_test':not real,'environment':'manual' if transfer else 'production' if real else 'sandbox'}
    from .payment_refunds import summary
    result['refund_summary']=summary(row.amount,row.refunded_total,row.refund_count)
    result['can_register_refund']=user.role==UserRole.SUPER_ADMIN and not transfer and row.refunded_total < row.amount
    if detail and transfer and user.role==UserRole.SUPER_ADMIN:
        result['bank_reference']=row.transfer.reference
    if detail and not transfer and user.role==UserRole.SUPER_ADMIN:
        result['flow_order_number']=row.public_flow_number
    return result


def filtered_payments(user, data):
    rows=payment_rows(user)
    if 'student_id' in data:
        student=get_object_or_404(financial_students(user),pk=data['student_id'])
        rows=rows.filter(Q(monthly_charge__student=student)|Q(extraordinary_charge__student=student))
    if data.get('search'):
        rows=rows.filter(Q(monthly_charge__student__display_name__icontains=data['search']) |
                         Q(extraordinary_charge__student__display_name__icontains=data['search']))
    if 'month' in data:
        rows=rows.alias(payment_year=ExtractYear('created_at',tzinfo=club_timezone()),
            payment_month=ExtractMonth('created_at',tzinfo=club_timezone())).filter(
                payment_year=data['month'].year,payment_month=data['month'].month)
    return rows.order_by('-created_at','-pk')
