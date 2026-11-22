import re
from datetime import date

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.pending_registration_views import StrictInputSerializer
from accounts.views import IsClubSuperAdmin
from config.time_display import club_timezone, format_club_datetime, time_context
from .models import MonthlyTariff, Student, TrainingGroup
from .notice_views import NoticeBaseView
from .tariffs import configure_tariff, effective_tariff, tariff_data


class MonthField(serializers.Field):
    def to_internal_value(self, value):
        if not isinstance(value, str) or re.fullmatch(r'[0-9]{4}-[0-9]{2}', value) is None:
            raise serializers.ValidationError('Usa año-mes, por ejemplo 2026-11.')
        try:
            month = date.fromisoformat(value + '-01')
        except ValueError:
            raise serializers.ValidationError('Selecciona un mes válido.') from None
        if month.year < 1900:
            raise serializers.ValidationError('Selecciona un mes desde 1900.')
        return month


class CLPField(serializers.IntegerField):
    def to_internal_value(self, value):
        # DRF IntegerField ordinarily accepts 1.0; currency here is an integer.
        if isinstance(value, bool) or not isinstance(value, int):
            raise serializers.ValidationError('Ingresa pesos enteros, sin decimales.')
        return super().to_internal_value(value)


class TariffQuery(StrictInputSerializer):
    month = MonthField(required=False)
    kind = serializers.ChoiceField(choices=['group', 'student'], default='group')
    search = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    page = serializers.IntegerField(min_value=1, required=False)


class TariffInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    month = MonthField()
    kind = serializers.ChoiceField(choices=['group', 'student'])
    target_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    amount = CLPField(min_value=0, max_value=2147483647, allow_null=True)
    revision = serializers.IntegerField(min_value=0)
    reason = serializers.CharField(max_length=300)

    def validate(self, data):
        if data['kind'] == 'group' and (data['amount'] is None or data['amount'] == 0):
            raise serializers.ValidationError({'amount': 'La tarifa de grupo debe ser mayor que cero.'})
        return data


class TariffAdminView(NoticeBaseView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    http_method_names = ['get', 'post', 'head', 'options']


def query_data(request):
    serializer = TariffQuery(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    data.setdefault('month', timezone.localdate(timezone=club_timezone()).replace(day=1))
    return data


def paginate(request, view, rows, serialize):
    paginator = PageNumberPagination(); paginator.page_size = 20
    page = paginator.paginate_queryset(rows, request, view=view)
    return paginator.get_paginated_response([serialize(row) for row in page])


class TariffListView(TariffAdminView):
    def get(self, request):
        data = query_data(request)
        rows = MonthlyTariff.objects.select_related('student', 'group').filter(month=data['month'])
        if data['kind'] == 'student':
            rows = rows.filter(student__isnull=False, student__display_name__icontains=data['search']).order_by('student__display_name', 'student_id')
        else:
            rows = rows.filter(group__isnull=False, group__name__icontains=data['search']).order_by('group__name', 'group_id')
        response = paginate(request, self, rows, tariff_data)
        response.data.update({'month': data['month'].strftime('%Y-%m'), 'kind': data['kind'], **time_context()})
        return response

    def post(self, request):
        serializer = TariffInput(data=request.data); serializer.is_valid(raise_exception=True)
        tariff, event, replayed = configure_tariff(request.user, serializer.validated_data)
        # A replay reports its original receipt separately from the current revision.
        return Response({'tariff': tariff_data(tariff), 'replayed': replayed,
            'receipt': {'revision': event.revision, 'amount': event.after_amount,
                        'created_at_display': format_club_datetime(event.created_at)}}, status=200 if replayed else 201)


class TariffOptionsView(TariffAdminView):
    http_method_names = ['get', 'head', 'options']

    def get(self, request):
        data = query_data(request)
        model = Student if data['kind'] == 'student' else TrainingGroup
        name_field = 'display_name' if model is Student else 'name'
        rows = model.objects.filter(**{f'{name_field}__icontains': data['search']}).order_by(name_field, 'pk')
        return paginate(request, self, rows, lambda row: {'id': row.pk, 'name': getattr(row, name_field)})


class TariffTargetView(TariffAdminView):
    http_method_names = ['get', 'head', 'options']

    def get(self, request, kind, target_id):
        if kind not in ['group', 'student']:
            raise serializers.ValidationError('Tipo de tarifa inválido.')
        data = query_data(request)
        target = get_object_or_404(Student if kind == 'student' else TrainingGroup, pk=target_id)
        row = MonthlyTariff.objects.select_related('student', 'group').filter(**{kind: target}, month=data['month']).first()
        result = {'tariff': tariff_data(row) if row else None,
            'target': {'id': target.pk, 'name': target.display_name if kind == 'student' else target.name},
            'month': data['month'].strftime('%Y-%m')}
        if kind == 'student':
            result['preview'] = effective_tariff(target, data['month'])
            result['preview_label'] = 'Referencia según grupo actual; no es una mensualidad emitida.'
        return Response(result)


class TariffHistoryView(TariffAdminView):
    http_method_names = ['get', 'head', 'options']

    def get(self, request, tariff_id):
        tariff = get_object_or_404(MonthlyTariff.objects.select_related('student', 'group'), pk=tariff_id)
        rows = tariff.changes.select_related('actor').order_by('-revision')
        response = paginate(request, self, rows, lambda event: {'revision': event.revision,
            'before_amount': event.before_amount, 'after_amount': event.after_amount,
            'reason': event.reason, 'actor_id': event.actor_id, 'actor_name': 'Administración',
            'created_at_display': format_club_datetime(event.created_at)})
        response.data['tariff'] = tariff_data(tariff)
        return response
