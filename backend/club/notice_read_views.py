"""Per-account read state and authorized resolution of an opaque push receipt."""
from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from accounts.models import User
from .models import NoticeRead, NoticePushDelivery
from .notice_views import NoticeBaseView, notice_data, readable_notices


def visible(user):
    return readable_notices(user).filter(withdrawn_at__isnull=True)


class NoticeUnreadView(NoticeBaseView):
    http_method_names = ['get']

    def get(self, request):
        if request.query_params:
            raise ValidationError('Solicitud no válida.')
        rows = visible(request.user).exclude(author=request.user).exclude(reads__user=request.user)
        return Response({'unread_count': rows.count()})


class NoticeReadView(NoticeBaseView):
    http_method_names = ['post']

    @transaction.atomic
    def post(self, request, notice_id):
        if request.query_params or request.data != {}:
            raise ValidationError('Solicitud no válida.')
        actor = User.objects.select_for_update(no_key=True).filter(pk=request.user.pk, is_active=True).first()
        if actor is None:
            raise PermissionDenied('No tienes permiso para consultar este aviso.')
        notice = visible(actor).filter(pk=notice_id).first()
        if notice is None:
            raise PermissionDenied('No tienes permiso para consultar este aviso.')
        NoticeRead.objects.get_or_create(notice=notice, user=actor)
        return Response({'id': str(notice.pk), 'is_read': True})


class NoticeOpenView(NoticeBaseView):
    http_method_names = ['get']

    def get(self, request, delivery_id):
        if request.query_params:
            raise ValidationError('Solicitud no válida.')
        delivery = NoticePushDelivery.objects.filter(pk=delivery_id, device__session__user=request.user).first()
        notice = (visible(request.user).select_related('author', 'group').filter(pk=delivery.notice_id).first()
                  if delivery is not None else None)
        if notice is None:
            raise PermissionDenied('Este aviso ya no está disponible para tu cuenta.')
        # The receipt is only a hint. Account ownership AND current resource
        # authorization are required, even if a different account is now logged in.
        return Response(notice_data(notice, request.user))
