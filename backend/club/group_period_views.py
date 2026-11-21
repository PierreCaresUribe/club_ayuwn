from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView
from accounts.views import IsClubSuperAdmin
from config.time_display import format_club_datetime
from .models import Student
from .student_history_views import StudentHistoryPagination, StudentHistoryQuerySerializer


class StudentGroupPeriodsView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    renderer_classes = [JSONRenderer]
    http_method_names = ['get', 'head', 'options']

    def get(self, request, student_id):
        query = StudentHistoryQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        student = get_object_or_404(Student, pk=student_id)
        rows = student.group_periods.select_related('group', 'opened_by', 'closed_by').order_by('-starts_at', '-pk')
        paginator = StudentHistoryPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        response = paginator.get_paginated_response([{
            'id': row.pk, 'group_name': row.group.name, 'enrollment_id': str(row.enrollment_id),
            'starts_at': row.starts_at.isoformat(), 'starts_at_display': format_club_datetime(row.starts_at),
            'ends_at': row.ends_at.isoformat() if row.ends_at else None,
            'ends_at_display': format_club_datetime(row.ends_at) if row.ends_at else None,
            'origin': row.origin, 'origin_name': row.get_origin_display(),
            'opened_by_name': (row.opened_by.get_full_name() or row.opened_by.username) if row.opened_by else 'Sistema',
            'closed_by_name': (row.closed_by.get_full_name() or row.closed_by.username) if row.closed_by else None,
            'start_reason': row.start_reason, 'end_reason': row.end_reason,
        } for row in page])
        response.data['student'] = {'id': student.pk, 'display_name': student.display_name}
        response['Cache-Control'] = 'no-store'
        return response
