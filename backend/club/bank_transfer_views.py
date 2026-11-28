from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.views import IsClubSuperAdmin
from .bank_transfers import transfer_data
from .models import BankTransfer
from .notice_views import NoticeBaseView


class BankTransferCreateView(NoticeBaseView):
    """Retired endpoint: old clients cannot register or replay manual payments."""
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['get', 'post']

    def get(self, request, kind, charge_id):
        return Response(
            {'detail': 'El registro manual de transferencias fue retirado. Los pagos se inician desde la aplicación mediante Flow.'},
            status=410,
        )

    def post(self, request, kind, charge_id):
        return self.get(request, kind, charge_id)


class BankTransferDetailView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['get']

    def get(self, request, transfer_id):
        row = get_object_or_404(BankTransfer.objects.select_related('credit'), pk=transfer_id)
        return Response({'transfer': transfer_data(row)})
