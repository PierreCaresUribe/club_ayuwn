from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from club.notice_views import NoticeBaseView
from club.student_identity import command_digest
from club.training_sessions import SessionConflict
from .contact_fields import GuardianPhoneField, phone_digest
from .models import AccountContactChange, User, UserRole
from .pending_registration_views import StrictInputSerializer


class ContactInput(StrictInputSerializer):
    request_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    contact_phone = GuardianPhoneField()


def contact_data(user):
    return {'id':user.pk, 'contact_phone':user.contact_phone, 'revision':user.contact_revision}


@method_decorator(sensitive_post_parameters(), name='dispatch')
class GuardianContactView(NoticeBaseView):
    def actor(self, request, *, lock=False):
        rows = User.objects.select_for_update(no_key=True) if lock else User.objects
        actor = rows.filter(pk=request.user.pk, is_active=True, role=UserRole.SUPER_ADMIN).first()
        if actor is None:
            raise PermissionDenied('Solo Administración puede gestionar el contacto del apoderado.')
        return actor

    def target(self, user_id, *, lock=False):
        rows = User.objects.select_for_update(no_key=True) if lock else User.objects
        target = rows.filter(pk=user_id, role=UserRole.GUARDIAN).first()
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
        before = phone_digest(target.contact_phone)
        target.contact_phone = data['contact_phone']
        target.contact_revision += 1
        target.save(update_fields=['contact_phone','contact_revision'])
        AccountContactChange.objects.create(actor=actor, target=target, request_id=data['request_id'],
            payload_digest=digest, before_digest=before, after_digest=phone_digest(target.contact_phone),
            revision=target.contact_revision)
        return Response(contact_data(target))
