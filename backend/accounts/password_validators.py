import re
import unicodedata

from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables
from zxcvbn import zxcvbn


def _letters(value):
    return "".join(char for char in unicodedata.normalize("NFKD", value).casefold()
                   if char.isalpha() and not unicodedata.combining(char))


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
        personal = set()
        if user is not None:
            for field in ("username", "first_name", "last_name", "email"):
                value = getattr(user, field, "") or ""
                if value:
                    inputs.add(value)
                    inputs.update(re.findall(r"\w+", value))
                    personal.add(value)
                    personal.update(re.findall(r"\w+", value))
            # The estimator does not reliably split a name joined to a shortened
            # surname. Include those personal combinations as guessing inputs,
            # rather than treating their extra letters as unrelated randomness.
            given = re.findall(r"\w+", getattr(user, "first_name", "") or "")
            family = re.findall(r"\w+", getattr(user, "last_name", "") or "")
            given = set(given[:8] + (["".join(given)] if given else []))
            family = set(family[:8] + (["".join(family)] if family else []))
            for first in given:
                for last in family:
                    for whole, abbreviated in ((first, last), (last, first)):
                        stop = min(len(abbreviated), self.max_length - len(whole))
                        for size in range(min(3, len(abbreviated)), stop + 1):
                            fragment = abbreviated[:size]
                            inputs.update((whole + fragment, fragment + whole))
                            personal.update((whole + fragment, fragment + whole))
        inputs.update(
            "".join(char for char in unicodedata.normalize("NFKD", value)
                    if not unicodedata.combining(char)).casefold()
            for value in list(inputs)
        )
        # Symbols, separators and a year do not make personal data unrelated.
        # Leave phrases with additional unrelated words to the strength estimator.
        letters = _letters(password)
        personal_only = len(letters) >= 3 and letters in {_letters(value) for value in personal}
        if personal_only or zxcvbn(password, user_inputs=sorted(inputs), max_length=self.max_length)["score"] < self.min_score:
            raise ValidationError(
                "Esta contraseña es demasiado predecible. Usa varias palabras poco relacionadas "
                "y evita repeticiones, secuencias o combinaciones con tus datos personales.",
                code="password_too_predictable",
            )

    def get_help_text(self):
        return (
            "Evita contraseñas comunes, repeticiones, secuencias y combinaciones "
            "predecibles con tu nombre, apellidos, sus abreviaturas o usuario."
        )
