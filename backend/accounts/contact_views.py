from django.db import IntegrityError, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from club.notice_views import NoticeBaseView
from club.student_identity import command_digest
from club.training_sessions import SessionConflict
from .contact_fields import GuardianPhoneField, AccountRunField, profile_digest, is_duplicate_run
from .models import AccountContactChange, User, UserRole
from .pending_registration_views import StrictInputSerializer


class ContactInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    contact_phone = GuardianPhoneField()
    contact_address = serializers.CharField(required=False, max_length=250, allow_blank=True)
    run = AccountRunField(required=False)


def contact_data(user):
    return {'id':user.pk, 'contact_phone':user.contact_phone, 'contact_address':user.contact_address,
            'run':user.run, 'revision':user.contact_revision}


@method_decorator(sensitive_post_parameters(), name='dispatch')
class GuardianContactView(NoticeBaseView):
    def actor(self, request, *, lock=False):
        rows = User.objects.select_for_update(no_key=True) if lock else User.objects
        actor = rows.filter(pk=request.user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
        if actor is None:
            raise PermissionDenied('Solo Administración puede gestionar estos datos.')
        return actor

    def target(self, user_id, *, lock=False):
        rows = User.objects.select_for_update(no_key=True) if lock else User.objects
        target = rows.filter(pk=user_id, role__in=[UserRole.GUARDIAN, UserRole.TEACHER]).first()
        if target is None:
            raise PermissionDenied('No tienes permiso para gestionar este contacto.')
        return target

    def get(self, request, user_id):
        if request.query_params:
            raise serializers.ValidationError('Solicitud no válida.')
        self.actor(request)
        return Response(contact_data(self.target(user_id)))

    @sensitive_variables()
    @transaction.atomic
    def post(self, request, user_id):
        if request.query_params:
            raise serializers.ValidationError('Solicitud no válida.')
        actor = self.actor(request, lock=True)
        data = ContactInput(data=request.data)
        data.is_valid(raise_exception=True)
        data = data.validated_data
        target = self.target(user_id, lock=True)
        digest = command_digest({'target':user_id, **data})
        previous = AccountContactChange.objects.filter(actor=actor, request_id=data['request_id']).first()
        if previous:
            if previous.payload_digest != digest:
                raise SessionConflict('Este envío ya se utilizó con otros datos.')
            return Response(contact_data(target))
        if target.contact_revision != data['revision']:
            raise SessionConflict('El contacto cambió. Actualiza antes de guardar.')
        # Bind every accepted request, including a save of the current value.
        before = profile_digest(target.contact_phone, target.contact_address, target.run)
        target.contact_phone = data['contact_phone']
        target.contact_address = data.get('contact_address', target.contact_address)
        target.run = data.get('run', target.run)
        target.contact_revision += 1
        try:
            with transaction.atomic():
                target.save(update_fields=['contact_phone','contact_address','run','contact_revision'])
        except IntegrityError as error:
            if is_duplicate_run(error):
                raise serializers.ValidationError({'run':'Ya existe una cuenta de este rol con ese RUN.'}) from None
            raise
        AccountContactChange.objects.create(actor=actor, target=target, request_id=data['request_id'],
            payload_digest=digest, before_digest=before, after_digest=profile_digest(target.contact_phone, target.contact_address, target.run),
            revision=target.contact_revision)
        return Response(contact_data(target))
