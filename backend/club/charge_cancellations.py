"""Cancel debt only; preserve issuance, provider truth and immutable payment evidence."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import User, UserRole
from accounts.pending_registration_views import StrictInputSerializer
from accounts.views import IsClubSuperAdmin
from config.time_display import format_club_datetime
from .models import ChargeCancellation, FlowOrder, PaymentCredit
from .notice_views import NoticeBaseView
from .student_identity import command_digest
from .tariffs import lock_financial_writes
from .training_sessions import SessionConflict


def cancellation_data(row):
    receipt = getattr(row, 'cancellation', None)
    if receipt is None: return None
    return {'id':str(receipt.pk), 'status':'cancelled', 'status_name':'Anulada',
        'reason':receipt.reason, 'at':format_club_datetime(receipt.created_at), 'actor_name':'Administración'}


def cancelled(row):
    return getattr(row, 'cancellation', None) is not None


def root(user):
    actor = User.objects.select_for_update(no_key=True).filter(pk=user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
    if actor is None: raise PermissionDenied('Solo Administración puede anular cobros.')
    return actor


def target(kind, identifier):
    from .flow_payments import source_model
    if kind not in ('monthly','extraordinary'): raise ValidationError('Tipo de cobro no válido.')
    row = get_object_or_404(source_model(kind).objects.select_for_update(), pk=identifier)
    return row, {kind+'_charge_id':row.pk}


def previous(actor, fields, data, digest):
    receipt = ChargeCancellation.objects.filter(actor=actor, request_id=data['request_id']).first()
    if receipt:
        if receipt.payload_digest != digest: raise SessionConflict('Este identificador ya se usó con otros datos.')
        return receipt
    if ChargeCancellation.objects.filter(**fields).exists():
        raise SessionConflict('Este cobro ya está anulado. Actualiza la consulta.')
    return None


def guard(fields):
    if PaymentCredit.objects.filter(**fields).exists():
        raise SessionConflict('No se puede anular un cobro con un pago confirmado.')
    if FlowOrder.objects.filter(**fields).exclude(state__in=['rejected','cancelled']).exists():
        raise SessionConflict('Hay un pago o intento Flow pendiente de revisión. Comprueba su estado antes de anular.')


@transaction.atomic
def prepare(user, kind, identifier, data, digest):
    lock_financial_writes(); actor = root(user)
    row, fields = target(kind, identifier)
    receipt = previous(actor, fields, data, digest)
    if receipt: return receipt, []
    guard(fields)
    return None, list(FlowOrder.objects.filter(**fields).order_by('pk'))


@transaction.atomic
def finish(user, kind, identifier, data, digest, proofs):
    lock_financial_writes(); actor = root(user)
    row, fields = target(kind, identifier)
    receipt = previous(actor, fields, data, digest)
    if receipt: return receipt, True
    guard(fields)
    orders = list(FlowOrder.objects.select_for_update().filter(**fields).order_by('pk'))
    if {order.pk for order in orders} != set(proofs):
        raise SessionConflict('Los intentos cambiaron durante la comprobación. Actualiza y vuelve a revisar.')
    for order in orders:
        latest = order.events.order_by('-id').first()
        if latest is None or latest.pk != proofs[order.pk]:
            raise SessionConflict('El estado de Flow cambió. Revisa los intentos antes de anular.')
    receipt = ChargeCancellation.objects.create(**fields, actor=actor, reason=data['reason'],
        request_id=data['request_id'], payload_digest=digest)
    return receipt, False


def verify_closed_orders(orders):
    from .flow_payments import verify_order, EMAIL_REJECTION
    proofs = {}
    # No financial transaction spans provider HTTP; every final state is revalidated.
    for order in orders:
        updated, verified = verify_order(order)
        latest = updated.events.order_by('-id').first()
        known_no_order = updated.state == 'rejected' and updated.flow_id is None and updated.token is None and updated.events.filter(
            action='creation_rejected', code__in=(EMAIL_REJECTION, 'reviewed_email')).exists()
        acceptable = latest and (latest.action == 'verified_'+updated.state or known_no_order)
        if not verified or updated.state not in ('rejected','cancelled') or not acceptable:
            raise SessionConflict('Flow no confirmó un cierre sin pago. El cobro se conserva para revisión.')
        proofs[order.pk] = latest.pk
    return proofs


def cancel_charge(user, kind, identifier, data):
    digest = command_digest({'kind':kind,'charge_id':str(identifier),**data})
    receipt, orders = prepare(user, kind, identifier, data, digest)
    if receipt: return receipt, True
    proofs = verify_closed_orders(orders)
    return finish(user, kind, identifier, data, digest, proofs)


class CancellationInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=300, trim_whitespace=True)


class ChargeCancellationView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['post']

    def post(self, request, kind, charge_id):
        if request.query_params: raise ValidationError('Solicitud no válida.')
        data = CancellationInput(data=request.data); data.is_valid(raise_exception=True)
        receipt, replayed = cancel_charge(request.user, kind, charge_id, data.validated_data)
        return Response({'cancellation':{'id':str(receipt.pk), 'charge_id':str(charge_id),
            'kind':kind, 'status':'cancelled','reason':receipt.reason,
            'at':format_club_datetime(receipt.created_at), 'actor_name':'Administración'},
            'replayed':replayed}, status=200 if replayed else 201)
