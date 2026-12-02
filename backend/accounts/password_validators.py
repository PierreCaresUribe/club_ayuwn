import re
import unicodedata

from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables
from zxcvbn import zxcvbn


_LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b",
         "@": "a", "$": "s", "!": "i"}


def _letters(value):
    return "".join(char for char in unicodedata.normalize("NFKD", value).casefold()
                   if char.isalpha() and not unicodedata.combining(char))


@sensitive_variables()
def _contains_personal_data(password, personal):
    folded = "".join(char for char in unicodedata.normalize("NFKD", password)
                     if not unicodedata.combining(char))
    # Preserve word and CamelCase boundaries for short names: Ana must not
    # match the middle of manzana, or Vera the middle of primavera.
    separated = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", folded)
    words = {word.casefold() for word in re.findall(r"[^\W\d_]+", separated)}
    candidates = (password, password.lstrip("!@#$%^&*()-_=+[]{};:'\",.<>/?\\|`~"))
    forms = {_letters(value) for value in candidates}
    for mapping in (_LEET, {**_LEET, "1": "l"}):
        forms.update(_letters(value.translate(str.maketrans(mapping))) for value in candidates)
    for value in personal:
        marker = _letters(value)
        if len(marker) >= 5 and any(marker in value for value in forms):
            return True
        if 3 <= len(marker) < 5 and (marker in words or any(value.startswith(marker) for value in forms)):
            return True
    return False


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
                    # A public email provider is not a personal identifier.
                    personal_value = value.partition("@")[0] if field == "email" else value
                    personal.add(personal_value)
                    personal.update(re.findall(r"\w+", personal_value))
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
        # The score is an estimate, not the personal-data policy. Extra words,
        # digits or symbols must not override a recognizable personal identifier.
        if _contains_personal_data(password, personal):
            raise ValidationError(
                "Esta contraseña es demasiado predecible. No incluyas tu nombre, apellidos o usuario, "
                "aunque añadas otras palabras, símbolos o años.",
                code="password_too_predictable",
            )
        if zxcvbn(password, user_inputs=sorted(inputs), max_length=self.max_length)["score"] < self.min_score:
            raise ValidationError(
                "Esta contraseña es demasiado predecible. Usa varias palabras poco relacionadas "
                "y evita repeticiones, secuencias o combinaciones con tus datos personales.",
                code="password_too_predictable",
            )

    def get_help_text(self):
        return (
            "No incluyas tu nombre, apellidos, sus abreviaturas o usuario. "
            "Evita también contraseñas comunes, repeticiones y secuencias."
        )
