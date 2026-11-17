import re
import unicodedata

from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables
from zxcvbn import zxcvbn


class PasswordStrengthValidator:
    def __init__(self, min_score=4, max_length=72):
        self.min_score = min_score
        self.max_length = max_length

    @sensitive_variables()
    def validate(self, password, user=None):
        if len(password) > self.max_length:
            raise ValidationError(
                "La contraseña debe tener como máximo %(length)d caracteres.",
                code="password_too_long", params={"length": self.max_length},
            )
        inputs = {
            "club", "ayuwn", "ayüwn", "patinaje", "clubayuwn", "clubayüwn",
            "club_ayuwn", "club ayuwn", "club ayüwn",
        }
        if user is not None:
            for field in ("username", "first_name", "last_name", "email"):
                value = getattr(user, field, "") or ""
                if value:
                    inputs.add(value)
                    inputs.update(re.findall(r"\w+", value))
        inputs.update(
            "".join(char for char in unicodedata.normalize("NFKD", value)
                    if not unicodedata.combining(char)).casefold()
            for value in list(inputs)
        )
        result = zxcvbn(password, user_inputs=sorted(inputs), max_length=self.max_length)
        if result["score"] < self.min_score:
            raise ValidationError(
                "Esta contraseña es demasiado predecible. Usa varias palabras poco relacionadas "
                "y evita repeticiones, secuencias o combinaciones con tus datos personales.",
                code="password_too_predictable",
            )

    def get_help_text(self):
        return (
            "Evita contraseñas comunes, repeticiones, secuencias y combinaciones "
            "predecibles con tu nombre, apellidos o usuario."
        )
