from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from accounts.views import IsClubSuperAdmin
from config.time_display import format_club_datetime, time_context

from .models import Student, StudentChange


class StudentHistoryQuerySerializer(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1)


class StudentHistoryPagination(PageNumberPagination):
    page_size = 20


def describe_changes(event):
    changes = []
    if "display_name" in event.changes:
        name = event.changes["display_name"]
        changes.append({
            "field": "display_name", "before": name["before"], "after": name["after"],
        })
    if "group" in event.changes:
        group = event.changes["group"]
        changes.append({
            "field": "group",
            "before": group["before"]["name"] if group["before"] else None,
            "after": group["after"]["name"] if group["after"] else None,
            "reason": group.get("reason"),
        })
    if "category" in event.changes:
        category = event.changes["category"]
        changes.append({
            "field": "category",
            "before": category["before"]["name"] if category["before"] else None,
            "after": category["after"]["name"] if category["after"] else None,
            **({"reason": category["reason"]} if "reason" in category else {}),
        })
    if "enrollment" in event.changes:
        changes.append({"field": "enrollment", **event.changes["enrollment"]})
    if "confirmation" in event.changes:
        changes.append({"field": "confirmation", **event.changes["confirmation"]})
    if "profile" in event.changes:
        changes.append({"field": "profile", **event.changes["profile"]})
    return changes


class StudentHistoryView(APIView):
    permission_classes = [IsAuthenticated, IsClubSuperAdmin]
    renderer_classes = [JSONRenderer]
    http_method_names = ["get", "head", "options"]

    def get(self, request, student_id):
        query = StudentHistoryQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        student = get_object_or_404(Student, pk=student_id)
        events = (
            StudentChange.objects.filter(student=student)
            .select_related("actor")
            .order_by("-created_at", "-pk")
        )
        paginator = StudentHistoryPagination()
        page = paginator.paginate_queryset(events, request, view=self)
        response = paginator.get_paginated_response([
            {
                "id": event.pk,
                "created_at": event.created_at.isoformat(),
                "created_at_display": format_club_datetime(event.created_at),
                "actor_name": event.actor.get_full_name() or event.actor.username,
                "actor_username": event.actor.username,
                "changes": describe_changes(event),
            }
            for event in page
        ])
        response.data["student"] = {"id": student.pk, "display_name": student.display_name}
        response.data.update(time_context())
        response["Cache-Control"] = "no-store"
        return response
