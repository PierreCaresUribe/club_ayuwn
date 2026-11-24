"""Restricted operational check; no public checkout, callback or payment mutation."""
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.views import IsClubSuperAdmin
from config.time_display import club_timezone, format_club_datetime
from .flow_client import FlowError, FlowSandboxClient
from .notice_views import NoticeBaseView


class FlowConnectionCheckView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['post']

    def post(self, request):
        if request.query_params or request.data != {}:
            return Response({'detail': 'La comprobación no acepta parámetros.'}, status=400)
        now = timezone.now()
        try:
            result = FlowSandboxClient.from_settings().check_connection(timezone.localdate(now, club_timezone()))
        except FlowError as error:
            return Response({'connected': False, 'code': error.code,
                             'detail': 'No se confirmó la conexión con Flow Sandbox. Revisa la configuración o reintenta.'},
                            status=503)
        return Response({**result, 'checked_at_display': format_club_datetime(now)})
