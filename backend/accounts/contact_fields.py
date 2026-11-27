import re
import json
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from club.identity_validation import normalize_run


def phone_digest(value):
    return salted_hmac('club-guardian-contact-v1', value, algorithm='sha256').hexdigest()


def profile_digest(phone, address='', run=None):
    data = json.dumps([phone, address, run], ensure_ascii=False, separators=(',', ':'))
    return salted_hmac('club-account-profile-v1', data, algorithm='sha256').hexdigest()


class AccountRunField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=32, allow_null=True, allow_blank=True, **kwargs)

    def run_validation(self, value=serializers.empty):
        value = super().run_validation(value)
        if value is serializers.empty:
            return value
        try:
            return normalize_run(value)
        except ValueError as error:
            raise serializers.ValidationError(str(error)) from None


def is_duplicate_run(error):
    return getattr(getattr(error.__cause__, 'diag', None), 'constraint_name', '') == 'accounts_role_run_unique'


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
