import copy
from unittest.mock import patch

from django.conf import settings
from django.db.models import Count
from django.test import TransactionTestCase, SimpleTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
import json

from accounts.models import AccountActivation, AccountRegistration, AuthSession, RoleChange, User, UserRole
from accounts.tests_activation_service import PASSWORD_A, PASSWORD_B
from config.render_database_access import connect_database
from demo_population import ACTOR, DATASET, GROUPS, ORIGIN, PEOPLE, STUDENTS, DemoAPI, DemoPopulation, DemoPopulationError
from .models import Guardianship, GuardianshipChange, Student, StudentRegistration, TeachingAssignment, TeachingAssignmentChange, TrainingGroup


class DemoDestinationTests(SimpleTestCase):
    def test_operator_rejects_unconfirmed_destinations(self):
        for url in ("http://club-ayuwn.onrender.com", "https://attacker.example", "https://club-ayuwn.onrender.com/other", "http://localhost:8000"):
            with self.subTest(url=url), self.assertRaises(DemoPopulationError):
                DemoAPI(url)


@override_settings(ALLOWED_HOSTS=["localhost", "testserver"], ACCOUNT_ACTIVATION_URL="https://club-ayuwn.onrender.com/activar/")
class DemoPopulationTests(TransactionTestCase):
    def setUp(self):
        config = settings.DATABASES["default"]
        assert config["NAME"].startswith("test_club_activation_")
        assert config["HOST"] == "127.0.0.1" and int(config["PORT"]) != 5432
        self.admin = User.objects.create_user(username=ACTOR, password=PASSWORD_A,
            role=UserRole.SUPER_ADMIN, is_staff=True, is_superuser=True)
        self.db = connect_database(config, autocommit=True)
        self.addCleanup(self.db.close)
        # Explicit categories for isolated synthetic fixtures only; never backfill demo data by group.
        self.state = {"dataset": DATASET, "initial_categories": {item[0]: "INICIO" for item in STUDENTS},
                      "student_profiles": {item[0]: {"birth_date": "2014-06-10", "contact_phone": "+56900000000"} for item in STUDENTS}}
        self.saved = None
        class InProcessAPI(DemoAPI):
            # Exercise real middleware, serializers, JWT authentication and
            # views. Network/TLS is checked separately against actual Render.
            def __init__(self):
                super().__init__(ORIGIN)
                self.client = APIClient()
            def call(self, method, path, data=None, *, token=None, expected=(200,)):
                headers = {"HTTP_AUTHORIZATION": "Bearer " + token} if token else {}
                response = self.client.generic(method, path,
                    data=json.dumps(data) if data is not None else "",
                    content_type="application/json", **headers)
                if response.status_code not in expected:
                    raise DemoPopulationError(f"Synthetic API returned HTTP {response.status_code} for {path}")
                return response.json() if response.content else None
        self.api = InProcessAPI()
        self.population = DemoPopulation(self.db, self.api, self.state, self.save)

    def save(self):
        self.saved = copy.deepcopy(self.state)

    def assert_structure(self):
        self.assertEqual(User.objects.count(), 15)
        self.assertEqual(User.objects.filter(role=UserRole.SUPER_ADMIN).count(), 1)
        self.assertEqual(User.objects.exclude(pk=self.admin.pk).filter(is_staff=True).count(), 0)
        self.assertEqual(User.objects.exclude(pk=self.admin.pk).filter(is_superuser=True).count(), 0)
        self.assertEqual(User.objects.filter(role=UserRole.GUARDIAN, is_active=True).count(), 3)
        self.assertEqual(User.objects.filter(role=UserRole.TEACHER, is_active=True).count(), 2)
        self.assertEqual(TrainingGroup.objects.count(), 2)
        self.assertEqual(Student.objects.count(), 9)
        self.assertFalse(Student.objects.annotate(n=Count("guardianships")).exclude(n=1).exists())
        self.assertEqual(Guardianship.objects.filter(kind="primary", can_view=True).count(), 9)
        self.assertFalse(Guardianship.objects.filter(can_pay=True).exists())
        self.assertFalse(Guardianship.objects.filter(can_justify_absence=True).exists())
        self.assertEqual(AccountRegistration.objects.count(), 14)
        self.assertEqual(AccountActivation.objects.filter(consumed_at__isnull=False).count(), 5)
        self.assertEqual(RoleChange.objects.count(), 14)
        self.assertEqual(StudentRegistration.objects.count(), 9)
        self.assertEqual(GuardianshipChange.objects.count(), 9)
        self.assertEqual(TeachingAssignment.objects.count(), 2)
        self.assertEqual(TeachingAssignmentChange.objects.count(), 2)
        raw = str(list(AccountRegistration.objects.values_list("payload", flat=True)))
        passwords = [item["password"] for item in self.state["people"].values()]
        self.assertEqual(len(set(passwords)), 5)
        for password in passwords:
            self.assertNotIn(password, raw)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password(PASSWORD_A))

    def test_complete_population_api_permissions_logout_and_repeat_preserve_edits(self):
        result = self.population.run(PASSWORD_A)
        self.assertEqual(result["newly_activated"], 5)
        self.assert_structure()
        for key, _, _, role, _ in PEOPLE:
            account = self.state["people"][key]
            token = self.api.login(account["username"], account["password"], role)
            allowed = {self.state["students"][s[0]] for s in STUDENTS if
                       (role == "guardian" and s[2] == key) or
                       (role == "teacher" and s[3] == ("morning" if key == "natalia" else "afternoon"))}
            listed = self.api.call("GET", "/api/alumnas/", token=token)
            self.assertEqual({item["id"] for item in listed}, allowed)
            forbidden = next(pk for pk in self.state["students"].values() if pk not in allowed)
            detail = self.api.call("GET", f"/api/alumnas/{forbidden}/", token=token, expected=(403,))
            self.assertNotIn("display_name", detail)
            self.api.call("GET", "/api/accounts/", token=token, expected=(403,))
            self.api.call("POST", "/api/auth/logout/", token=token, expected=(204,))
            self.api.call("GET", "/api/alumnas/", token=token, expected=(401,))
        student = Student.objects.get(pk=self.state["students"]["emilia"])
        student.display_name = "Emilia Rojas Solís (actualizado)"
        student.save(update_fields=["display_name"])
        group = TrainingGroup.objects.get(pk=self.state["groups"]["morning"])
        group.name = "Grupo Mañana (actualizado)"
        group.save(update_fields=["name"])
        guardian = User.objects.get(username="camila.solis")
        guardian.set_password(PASSWORD_B)
        guardian.save(update_fields=["password"])
        encoded = guardian.password
        assignment = TeachingAssignment.objects.get(teacher__username="natalia.ferrada")
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        repeated = self.population.run(PASSWORD_A)
        self.assertEqual(repeated["newly_activated"], 0)
        self.assert_structure()
        student.refresh_from_db(); group.refresh_from_db(); guardian.refresh_from_db(); assignment.refresh_from_db()
        self.assertEqual(student.display_name, "Emilia Rojas Solís (actualizado)")
        self.assertEqual(group.name, "Grupo Mañana (actualizado)")
        self.assertEqual(guardian.password, encoded)
        self.assertIsNotNone(assignment.revoked_at)
        self.assertFalse(AuthSession.objects.filter(revoked_at__isnull=True).exists())

    def test_existing_unrelated_user_is_never_adopted_or_changed(self):
        unrelated = User.objects.create_user(username="camila.solis", password=PASSWORD_B, role=UserRole.GUARDIAN)
        with self.assertRaises(DemoPopulationError):
            self.population.run(PASSWORD_A)
        unrelated.refresh_from_db()
        self.assertTrue(unrelated.check_password(PASSWORD_B))
        self.assertEqual(User.objects.count(), 2)
        self.assertFalse(TrainingGroup.objects.exists())
        self.assertFalse(AccountRegistration.objects.exists())

    def test_interrupted_load_resumes_without_duplicates_or_students_without_guardians(self):
        original = self.api.call
        def fail(method, path, data=None, **kwargs):
            if path == "/api/alumnas/registro/" and data["display_name"].startswith("Sofía"):
                raise DemoPopulationError("Synthetic interruption")
            return original(method, path, data, **kwargs)
        with patch.object(self.api, "call", side_effect=fail), self.assertRaises(DemoPopulationError):
            self.population.run(PASSWORD_A)
        self.assertEqual(Student.objects.count(), 3)
        self.assertFalse(Student.objects.annotate(n=Count("guardianships")).exclude(n=1).exists())
        self.population.run(PASSWORD_A)
        self.assert_structure()

    def test_lost_private_state_never_resets_activated_passwords(self):
        self.population.run(PASSWORD_A)
        encoded = list(User.objects.order_by("id").values_list("password", flat=True))
        population = DemoPopulation(self.db, self.api, {"dataset": DATASET}, lambda: None)
        with self.assertRaises(DemoPopulationError):
            population.run(PASSWORD_A)
        self.assertEqual(encoded, list(User.objects.order_by("id").values_list("password", flat=True)))
        self.assertEqual(Student.objects.count(), 9)
