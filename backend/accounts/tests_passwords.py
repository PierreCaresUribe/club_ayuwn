from uuid import uuid4

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .models import User
from .registration_views import AccountRegistrationSerializer


class PasswordPolicyTests(SimpleTestCase):
    def setUp(self):
        self.user = User(
            first_name="Marcela", last_name="Valdés Rojas", username="marcela.valdes",
        )

    def test_rejects_predictable_passwords(self):
        examples = {
            "name_year_symbols": "Marcela2026!!!!",
            "surname_year_symbols": "Valdes2026!!!!!!",
            "common_word_repeated": "passwordpassword",
            "numeric_sequence": "123456789012345678",
            "alphabet_sequence": "abcdefghijklmnop",
            "keyboard_pattern": "Qwerty123456789!",
            "club_word_repeated": "patinajepatinajepatinaje",
            "club_name_year_symbols": "ClubAyuwn2026!!!",
        }
        for label, password in examples.items():
            with self.subTest(case=label):
                with self.assertRaises(ValidationError):
                    validate_password(password, user=self.user)

    def test_accepts_long_phrases_without_composition_rules(self):
        for password in (
            "piedras nubes reman por el lago",
            "nubes ámbar reman sobre lagos verdes",
            "h7#Kq9!Wm3$Xp8%",
        ):
            validate_password(password, user=self.user)

    def test_personal_data_is_rejected_even_with_additional_words(self):
        for password in (
            "@MarcelaContraseña2026", "@marcela.valdesContraseña2026",
            "@MarcelaValPassword2026", "piedras Marcela nubes reman por el lago",
            "nubes MÁRCELÁ faros cruzan entre montañas",
            "@M4rc3l4Contraseña2026", "@Va1desContraseña2026",
        ):
            with self.subTest(case="personal_data_with_extra_words"):
                with self.assertRaises(ValidationError) as error:
                    validate_password(password, user=self.user)
                self.assertIn("password_too_predictable", [item.code for item in error.exception.error_list])
                self.assertNotIn(password, str(error.exception))

    def test_short_names_do_not_match_inside_unrelated_words(self):
        user = User(first_name="Ana", last_name="Vera", username="ana.vera")
        validate_password("manzanas caen bajo la primavera lejana", user=user)

    def test_rejects_name_and_abbreviated_surname_with_year(self):
        for password in (
            "@MarcelaVal2002", "@MarcelaRoj2002", "@ValMarcela2002",
            "@ValdesMar2002!!", "@MARCELAVAL2002", "@MarcelaVald2002",
        ):
            with self.subTest(case="personal_name_abbreviation"):
                with self.assertRaises(ValidationError) as error:
                    validate_password(password, user=self.user)
                self.assertIn("password_too_predictable", [item.code for item in error.exception.error_list])
                self.assertNotIn(password, str(error.exception))

    def test_joined_multiple_given_names_are_personal_inputs(self):
        user = User(first_name="Gabriela Teresa", last_name="Contreras", username="gabriela.contreras")
        with self.assertRaises(ValidationError):
            validate_password("@GabrielaTeresaCon2002", user=user)

    def test_registration_rejects_combined_personal_data_for_both_roles(self):
        password = "@MarcelaVal2002"
        for role in ("guardian", "teacher"):
            with self.subTest(role=role):
                serializer = AccountRegistrationSerializer(data={
                    "request_id": str(uuid4()), "role": role,
                    "first_name": "Marcela", "last_name": "Valdés Rojas",
                    "password": password, "password_confirm": password,
                })
                self.assertFalse(serializer.is_valid())
                self.assertIn("password", serializer.errors)
                self.assertNotIn(password, str(serializer.errors))

    def test_enforces_length_boundaries(self):
        with self.assertRaises(ValidationError):
            validate_password("brisanuevaazul", user=self.user)
        maximum = settings.PASSWORD_MAX_LENGTH
        password = (
            "orquídea nube faro cobre brisa vela sauce mapa jade risco duna pluma"
        ).ljust(maximum, "x")
        validate_password(password, user=self.user)
        with self.assertRaises(ValidationError) as error:
            validate_password(password + "x", user=self.user)
        self.assertIn("password_too_long", [entry.code for entry in error.exception.error_list])

    def test_registration_checks_personal_data_and_hides_password_in_errors(self):
        password = "Marcela2026!!!!"
        serializer = AccountRegistrationSerializer(data={
            "request_id": str(uuid4()), "role": "guardian",
            "first_name": "Marcela", "last_name": "Valdés Rojas",
            "password": password, "password_confirm": password,
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("password", serializer.errors)
        self.assertIn("predecible", str(serializer.errors))
        self.assertNotIn(password, str(serializer.errors))
