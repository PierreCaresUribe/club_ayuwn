import re
from django.utils.crypto import salted_hmac
from rest_framework import serializers


def phone_digest(value):
    return salted_hmac('club-guardian-contact-v1', value, algorithm='sha256').hexdigest()


class GuardianPhoneField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=64, **kwargs)

    def to_internal_value(self, value):
        text = super().to_internal_value(value)
        if not re.fullmatch(r'[+0-9 ()-]+', text):
            raise serializers.ValidationError('Ingresa un celular válido.')
        phone = re.sub(r'[ ()-]', '', text)
        if re.fullmatch(r'[0-9]{8}', phone):
            phone = '+569' + phone
        if not re.fullmatch(r'\+[1-9][0-9]{6,14}', phone):
            raise serializers.ValidationError('Ingresa los 8 dígitos del celular o el número completo con +.')
        return phone
