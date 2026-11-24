from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.pending_registration_views import StrictInputSerializer
from accounts.views import IsClubSuperAdmin
from .bank_transfers import confirm_transfer, transfer_data, transfer_preview
from .models import BankTransfer
from .notice_views import NoticeBaseView
from .tariff_views import CLPField


class TransferInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    amount = CLPField(min_value=1, max_value=2147483647)
    reference = serializers.CharField(max_length=100)
    received_on = serializers.DateField()
    verified_received = serializers.BooleanField()


class BankTransferCreateView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['get', 'post']

    def get(self, request, kind, charge_id):
        if request.query_params:
            return Response({'detail':'Solicitud no válida.'},status=400)
        return Response(transfer_preview(kind, charge_id))

    def post(self, request, kind, charge_id):
        if request.query_params:
            return Response({'detail':'Solicitud no válida.'},status=400)
        data = TransferInput(data=request.data)
        data.is_valid(raise_exception=True)
        row, replayed = confirm_transfer(request.user, kind, charge_id, data.validated_data)
        return Response({'transfer':transfer_data(row), 'replayed':replayed},status=200 if replayed else 201)


class BankTransferDetailView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['get']

    def get(self, request, transfer_id):
        row = get_object_or_404(BankTransfer.objects.select_related('credit'), pk=transfer_id)
        return Response({'transfer':transfer_data(row)})
