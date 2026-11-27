"""Persistent notices, with authorization evaluated again on every request."""
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import JSONParser
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User, UserRole
from accounts.pending_registration_views import StrictInputSerializer
from config.time_display import format_club_datetime
from .models import Notice, NoticeRead, TeachingAssignment, TrainingGroup
from .views import readable_students


def active_assignments(user, now):
    return TeachingAssignment.objects.filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=now),
        teacher=user, starts_at__lte=now, revoked_at__isnull=True,
    )


def publication_groups(user):
    if user.role == UserRole.SUPER_ADMIN:
        return TrainingGroup.objects.all()
    if user.role == UserRole.TEACHER:
        return TrainingGroup.objects.filter(pk__in=active_assignments(user, timezone.now()).values("group_id"))
    return TrainingGroup.objects.none()


def readable_notices(user):
    if user.role == UserRole.SUPER_ADMIN:
        return Notice.objects.all()
    if user.role == UserRole.TEACHER:
        groups = active_assignments(user, timezone.now()).values("group_id")
    elif user.role == UserRole.GUARDIAN:
        students = readable_students(user)
        groups = students.values("current_group_id")
        ordinary = Q(cancelled_session__isnull=True) & (Q(scope=Notice.Scope.GENERAL) | Q(group_id__in=groups))
        cancellations = Q(cancellation_recipients__guardian=user,
                          cancellation_recipients__student_id__in=students.values('pk'))
        return Notice.objects.filter(ordinary | cancellations).distinct()
    else:
        raise PermissionDenied("No tienes permiso para consultar avisos.")
    return Notice.objects.filter(Q(scope=Notice.Scope.GENERAL) | Q(group_id__in=groups))


def require_current_teaching_assignment(actor, group_id):
    assignments = list(TeachingAssignment.objects.select_for_update().filter(
        teacher=actor, group_id=group_id, revoked_at__isnull=True,
    ).order_by("pk"))
    now = timezone.now()
    if not any(item.starts_at <= now and (item.ends_at is None or item.ends_at > now) for item in assignments):
        raise PermissionDenied("No tienes una asignación vigente para ese grupo.")


def notice_data(notice, user):
    return {
        "id": str(notice.pk), "title": notice.title, "body": notice.body,
        "is_urgent": notice.is_urgent,
        "is_read": notice.author_id == user.pk or (
            notice.read_by_user if hasattr(notice, 'read_by_user')
            else NoticeRead.objects.filter(notice=notice, user=user).exists()),
        "scope": notice.scope, "group_id": notice.group_id,
        "group_name": notice.group.name if notice.group_id else None,
        "author_name": (
            "Administración" if notice.author.role == UserRole.SUPER_ADMIN
            else notice.author.get_full_name().strip() or "Docente"
        ),
        "created_at": notice.created_at.isoformat(),
        "created_at_display": format_club_datetime(notice.created_at),
        "can_withdraw": notice.withdrawn_at is None and (
            user.role == UserRole.SUPER_ADMIN
            or (user.role == UserRole.TEACHER and notice.author_id == user.pk)
        ),
    }


class NoticeInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    scope = serializers.ChoiceField(choices=Notice.Scope.choices)
    group_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    title = serializers.CharField(max_length=120)
    body = serializers.CharField(max_length=2000)

    def validate(self, data):
        if (data["scope"] == Notice.Scope.GROUP) != ("group_id" in data):
            raise serializers.ValidationError({"group_id": "Selecciona un grupo únicamente para un aviso de grupo."})
        return data


class NoticeConflict(APIException):
    status_code = 409
    default_detail = "Esta publicación ya se utilizó con otro contenido. Abre un nuevo aviso."


class NoticeBaseView(APIView):
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        return response


class NoticeOptionsView(NoticeBaseView):
    def get(self, request):
        groups = publication_groups(request.user).order_by("name", "pk")
        return Response({
            "can_publish": request.user.role == UserRole.SUPER_ADMIN or groups.exists(),
            "can_publish_general": request.user.role == UserRole.SUPER_ADMIN,
            "groups": list(groups.values("id", "name")),
        })


class NoticeListView(NoticeBaseView):
    def get(self, request):
        notices = readable_notices(request.user).filter(withdrawn_at__isnull=True).annotate(
            read_by_user=Exists(NoticeRead.objects.filter(notice_id=OuterRef('pk'), user=request.user))
        ).select_related("author", "group").order_by("-created_at", "-pk")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(notices, request, view=self)
        return paginator.get_paginated_response([notice_data(notice, request.user) for notice in page])

    @transaction.atomic
    def post(self, request):
        serializer = NoticeInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        actor = User.objects.select_for_update().filter(pk=request.user.pk).first()
        if actor is None or not actor.is_active or actor.role not in (UserRole.SUPER_ADMIN, UserRole.TEACHER):
            raise PermissionDenied("No tienes permiso para publicar avisos.")
        group_id = data.get("group_id")
        if data["scope"] == Notice.Scope.GENERAL:
            if actor.role != UserRole.SUPER_ADMIN:
                raise PermissionDenied("Solo administración puede publicar un aviso general.")
        else:
            if not TrainingGroup.objects.filter(pk=group_id).exists():
                raise PermissionDenied("No tienes permiso para publicar en ese grupo.")
            if actor.role == UserRole.TEACHER:
                require_current_teaching_assignment(actor, group_id)
        # Revalidate permission even on retries after assignment revocation.
        existing = Notice.objects.select_for_update(of=("self",)).select_related("author", "group").filter(author=actor, request_id=data["request_id"]).first()
        if existing:
            if existing.withdrawn_at is not None:
                raise NoticeConflict("Este aviso fue retirado y no se volverá a publicar.")
            if any(getattr(existing, field) != data.get(field) for field in ("scope", "group_id", "title", "body")):
                raise NoticeConflict()
            return Response(notice_data(existing, actor))
        notice = Notice.objects.create(author=actor, **data)
        from .notice_push import enqueue_notice
        enqueue_notice(notice)
        return Response(notice_data(notice, actor), status=201)


class NoticeDetailView(NoticeBaseView):
    def get(self, request, notice_id):
        notice = readable_notices(request.user).select_related("author", "group").filter(pk=notice_id, withdrawn_at__isnull=True).first()
        if notice is None:
            raise PermissionDenied("No tienes permiso para consultar este aviso.")
        return Response(notice_data(notice, request.user))


class NoticeWithdrawalInput(StrictInputSerializer):
    reason = serializers.CharField(required=False, default="", allow_blank=True, max_length=300)


class NoticeWithdrawView(NoticeBaseView):
    @transaction.atomic
    def post(self, request, notice_id):
        serializer = NoticeWithdrawalInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = User.objects.select_for_update().filter(pk=request.user.pk, is_active=True).first()
        if actor is None or actor.role not in (UserRole.SUPER_ADMIN, UserRole.TEACHER):
            raise PermissionDenied("No tienes permiso para retirar avisos.")
        notice = Notice.objects.select_for_update().filter(pk=notice_id).first()
        if notice is None:
            raise PermissionDenied("No tienes permiso para retirar este aviso.")
        if actor.role == UserRole.TEACHER:
            if notice.author_id != actor.pk:
                raise PermissionDenied("Solo puedes retirar tus propios avisos.")
            require_current_teaching_assignment(actor, notice.group_id)
        if notice.withdrawn_at is None:
            notice.withdrawn_at = timezone.now()
            notice.withdrawn_by = actor
            notice.withdrawal_reason = serializer.validated_data["reason"]
            notice.save(update_fields=["withdrawn_at", "withdrawn_by", "withdrawal_reason"])
        return Response(status=204)
