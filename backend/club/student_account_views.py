"""Admin-issued account and scoped, read-only pupil portal."""
from datetime import timedelta
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from accounts.activation_service import IN_PERSON_ACTIVATION_MODE, issue_activation_code
from accounts.models import AccountRegistration, RoleChange, User, UserRole
from accounts.pending_registration_views import PendingAccountRegistrationView, StrictInputSerializer
from accounts.registration_views import AccountRegistrationConflict, create_named_account
from accounts.student_scope import student_is_enrolled
from config.time_display import club_timezone, format_club_datetime
from .models import Enrollment, Evaluation, Notice, Student, StudentAccount
from .notice_views import NoticeBaseView
from .student_progress import student_sessions
from .training_sessions import public_actor


class StudentAccountInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    identity_verified = serializers.BooleanField()


def current_enrollment(student):
    return Enrollment.objects.filter(student=student, starts_at__lte=timezone.now(),
        ends_at__isnull=True, status__in=['habilitada', 'suspendida']).exists()


class StudentAccountView(PendingAccountRegistrationView):
    http_method_names = ['get', 'post', 'head', 'options']

    def get(self, request, student_id):
        student = get_object_or_404(Student, pk=student_id)
        link = StudentAccount.objects.select_related('user').filter(student=student).first()
        return Response({'student_name':student.display_name,
            'can_create':link is None and current_enrollment(student),
            'account':None if link is None else {
                'id':link.user_id, 'username':link.user.username,
                'state':'pending_activation' if not link.user.has_usable_password()
                    else 'active' if link.user.is_active else 'inactive'}})

    @sensitive_variables()
    @transaction.atomic
    def post(self, request, student_id):
        serializer = StudentAccountInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data['identity_verified'] is not True:
            raise serializers.ValidationError({'identity_verified':'Verifica la identidad antes de entregar el acceso.'})
        actor = User.objects.select_for_update().filter(pk=request.user.pk,
            is_active=True, role=UserRole.SUPER_ADMIN).first()
        if actor is None:
            raise PermissionDenied('Solo Administración puede crear una cuenta de alumna.')
        student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
        previous = AccountRegistration.objects.select_related('target').filter(
            actor=actor, request_id=data['request_id']).first()
        if previous is not None:
            if previous.payload.get('student_public_id') != str(student.public_id):
                raise AccountRegistrationConflict('Este envío corresponde a otro registro.')
            return self.account_response(previous.target, status.HTTP_200_OK)
        if StudentAccount.objects.filter(student=student).exists():
            raise AccountRegistrationConflict('Esta alumna ya tiene una cuenta. Gestiona su acceso desde Cuentas y acceso.')
        if not current_enrollment(student):
            raise serializers.ValidationError({'detail':'La alumna necesita una matrícula vigente para crear su cuenta.'})
        names = student.display_name.split(maxsplit=1)
        if len(names) < 2:
            raise serializers.ValidationError({'detail':'Completa los nombres y apellidos de la alumna antes de crear su cuenta.'})
        user = create_named_account({'first_name':names[0],
            'last_name':names[1], 'role':UserRole.STUDENT},
            password=None, is_active=False)
        StudentAccount.objects.create(student=student, user=user, created_by=actor)
        RoleChange.objects.create(actor=actor, target=user, previous_role='', new_role=UserRole.STUDENT)
        AccountRegistration.objects.create(actor=actor, target=user, request_id=data['request_id'],
            payload={'first_name':user.first_name, 'last_name':user.last_name,
                'role':UserRole.STUDENT, 'username':user.username,
                'student_public_id':str(student.public_id), 'identity_verified':True,
                'activation_mode':IN_PERSON_ACTIVATION_MODE})
        activation = issue_activation_code(actor_id=actor.pk, user_id=user.pk)
        return self.account_response(user, status.HTTP_201_CREATED, activation=activation)


class StudentPortalQuery(StrictInputSerializer):
    section = serializers.ChoiceField(choices=['profile','schedule','evaluations','notices'], default='profile')
    page = serializers.IntegerField(min_value=1, max_value=10000, default=1)


class StudentPortalView(NoticeBaseView):
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'head', 'options']

    def get(self, request):
        if request.user.role != UserRole.STUDENT or not student_is_enrolled(request.user.pk):
            raise PermissionDenied('Tu cuenta no tiene una ficha con matrícula vigente disponible.')
        student = get_object_or_404(Student.objects.select_related('current_group'),
            student_account__user=request.user)
        query = StudentPortalQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        section, page = query.validated_data['section'], query.validated_data['page']
        profile = {'display_name':student.display_name,
            'group_name':student.current_group.name if student.current_group else None,
            'category_name':student.get_category_display() if student.category else None}
        results, count = [], 0
        if section == 'schedule':
            today = timezone.localdate(timezone=club_timezone())
            rows = student_sessions(request.user,student,today,today+timedelta(days=90),timezone.now())
            rows = rows.select_related('group').order_by('starts_at','pk')
            count = rows.count()
            results = [{'id':str(row.pk), 'title':row.group.name,
                'detail':f'{format_club_datetime(row.starts_at)} — {format_club_datetime(row.ends_at)}',
                'status':'Cancelado' if row.status=='cancelled' else 'Programado'}
                for row in rows[(page-1)*20:page*20]]
        elif section == 'evaluations':
            rows = Evaluation.objects.filter(student=student).select_related('author','group').order_by('-evaluation_date','-pk')
            count = rows.count()
            results = [{'id':str(row.pk), 'title':row.criterion,
                'detail':f'{row.evaluation_date:%d/%m/%Y} · {public_actor(row.author)} · {row.group.name}',
                'grade':format(row.grade,'.1f')} for row in rows[(page-1)*20:page*20]]
        elif section == 'notices':
            rows = Notice.objects.filter(withdrawn_at__isnull=True).filter(
                Q(scope='general') | Q(scope='group',group_id=student.current_group_id))
            rows = rows.select_related('author').order_by('-created_at','-pk')
            count = rows.count()
            results = [{'id':str(row.pk), 'title':row.title, 'body':row.body,
                'detail':f'{public_actor(row.author)} · {format_club_datetime(row.created_at)}',
                'urgent':row.is_urgent} for row in rows[(page-1)*20:page*20]]
        if page > 1 and not results:
            raise serializers.ValidationError({'page':'Página no disponible.'})
        return Response({'student':profile, 'section':section, 'count':count,
            'next_page':page+1 if page*20<count else None,
            'previous_page':page-1 if page>1 else None, 'results':results,
            'period_note':'Desde hoy y hasta los próximos 90 días.' if section=='schedule' else ''})
