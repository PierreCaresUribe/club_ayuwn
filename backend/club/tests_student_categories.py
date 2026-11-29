from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Enrollment, EnrollmentChange, Guardianship, Student, StudentCategory, StudentChange, StudentRegistration
from .tests_notices import NoticeFixtures


class CategoryFixtures(NoticeFixtures):
    def assert_registration_replay(self, first, replay):
        expected=dict(first.data)
        if expected.get('account') is not None:
            expected['account']={**expected['account'],'activation':None}
        self.assertEqual(replay.status_code,200)
        self.assertEqual(replay.data,expected)

    def registration(self, **changes):
        return {"request_id": str(uuid4()), "display_name": "Julieta Fuentes Contreras",
                "identity_verified": True,
                "group_id": self.b.pk, "guardian_id": self.guardian.pk, "category": "PREPARACION",
                "birth_date": "2014-06-10", "contact_phone": "+56900000000", **changes}

    def register(self, data=None, person=None):
        with override_settings(ACCOUNT_ACTIVATION_URL='https://club-demo.onrender.com/activar/'):
            return self.client_for(person or self.root).post("/api/alumnas/registro/", data or self.registration(), format="json")

    def assign(self, category="INTERMEDIO", revision=0, person=None, **extra):
        return self.client_for(person or self.root).post(f"/api/alumnas/{self.student.pk}/categoria-inicial/",
            {"category": category, "revision": revision, **extra}, format="json")


class StudentCategoryTests(CategoryFixtures, TestCase):
    def setUp(self):
        self.people()

    def test_catalog_uses_confirmed_codes_and_names(self):
        response = self.client_for(self.root).get("/api/alumnas/registro/")
        self.assertEqual(response.data["categories"], [
            {"code": "INICIO", "name": "Inicio"}, {"code": "INTERMEDIO", "name": "Intermedio"},
            {"code": "PREPARACION", "name": "Preparación"}, {"code": "FEDERADA", "name": "Federada"}])
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_registration_records_category_tutela_and_audit_atomically(self):
        now = timezone.now()
        response = self.register()
        self.assertEqual(response.status_code, 201)
        student = Student.objects.get(pk=response.data["id"])
        self.assertEqual(student.category, "PREPARACION")
        self.assertEqual(student.current_group, self.b)
        self.assertTrue(Guardianship.objects.filter(student=student, guardian=self.guardian, can_view=True).exists())
        change = StudentChange.objects.get(student=student)
        self.assertEqual(change.actor, self.root)
        self.assertGreaterEqual(change.created_at, now)
        self.assertEqual(change.changes["category"], {"before": None, "after": {"code": "PREPARACION", "name": "Preparación"}})

    def test_new_registration_requires_valid_category_without_partial_records(self):
        for value in (None, "", "INICIACION", "Inicio", "AVANZADO"):
            data = self.registration(category=value)
            self.assertEqual(self.register(data).status_code, 400)
        data = self.registration(); del data["category"]
        self.assertEqual(self.register(data).status_code, 400)
        self.assertEqual(Student.objects.count(), 2)
        self.assertFalse(StudentRegistration.objects.exists())

    def test_registration_retries_do_not_duplicate_or_change_category(self):
        data = self.registration()
        first = self.register(data)
        self.assert_registration_replay(first,self.register(data))
        self.assertEqual(self.register({**data, "category": "FEDERADA"}).status_code, 409)
        self.assertEqual(Student.objects.count(), 3)
        self.assertEqual(StudentChange.objects.count(), 1)

    def test_legacy_registration_retry_preserves_missing_category_and_existing_edits(self):
        data = self.registration(); data.pop("category")
        data.pop('identity_verified')
        data.pop("birth_date"); data.pop("contact_phone")
        payload = {key: value for key, value in data.items() if key != "request_id"}
        StudentRegistration.objects.create(actor=self.root, student=self.student, request_id=data["request_id"], payload=payload)
        self.assign("FEDERADA")
        response = self.register(data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["id"], self.student.pk)
        self.student.refresh_from_db()
        self.assertEqual(self.student.category, "FEDERADA")
        self.assertEqual(self.student.display_name, "Emilia Rojas Solís")

    def test_initial_assignment_preserves_group_name_and_tutela(self):
        now = timezone.now()
        self.assertEqual(self.assign().status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual((self.student.category, self.student.revision), ("INTERMEDIO", 1))
        self.assertEqual(self.student.current_group, self.a)
        self.assertEqual(self.student.display_name, "Emilia Rojas Solís")
        self.assertEqual(Guardianship.objects.get(student=self.student).pk, self.link.pk)
        event = StudentChange.objects.get(student=self.student)
        self.assertEqual(event.actor, self.root)
        self.assertGreaterEqual(event.created_at, now)

    def test_no_second_assignment_or_administrative_promotion(self):
        self.assign()
        self.assertEqual(self.assign("FEDERADA", revision=1).status_code, 409)
        self.assertEqual(self.assign().status_code, 409)
        self.assertEqual(StudentChange.objects.count(), 1)
        self.student.refresh_from_db()
        self.assertEqual(self.student.category, "INTERMEDIO")

    def test_stale_revision_does_not_assign_category(self):
        self.student.revision = 1; self.student.save(update_fields=["revision"])
        self.assertEqual(self.assign().status_code, 409)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.category)
        self.assertFalse(StudentChange.objects.exists())

    def test_non_admin_cannot_assign_or_register(self):
        for person in (self.teacher, self.guardian, self.other):
            self.assertEqual(self.assign(person=person).status_code, 403)
            self.assertEqual(self.register(person=person).status_code, 403)
        self.assertFalse(StudentChange.objects.exists())

    def test_anonymous_and_inactive_sessions_rejected(self):
        path = f"/api/alumnas/{self.student.pk}/categoria-inicial/"
        self.assertEqual(APIClient().post(path, {"category": "INICIO", "revision": 0}).status_code, 401)
        self.root.is_active = False; self.root.save(update_fields=["is_active"])
        self.assertEqual(self.assign().status_code, 401)

    def test_forged_author_time_group_or_category_on_patch_rejected(self):
        for extra in ({"actor": self.teacher.pk}, {"created_at": "2030-01-01"}, {"group_id": self.b.pk}):
            self.assertEqual(self.assign(**extra).status_code, 400)
        response = self.client_for(self.root).patch(f"/api/alumnas/{self.student.pk}/",
            {"revision": 0, "category": "FEDERADA"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.student.refresh_from_db()
        self.assertIsNone(self.student.category)

    def test_database_rejects_unknown_codes_and_accepts_unclassified_legacy(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Student.objects.filter(pk=self.student.pk).update(category="Inicio")
        self.student.refresh_from_db()
        self.assertIsNone(self.student.category)
        for code in StudentCategory.values:
            Student.objects.filter(pk=self.student.pk).update(category=code)

    def test_categories_do_not_expand_teacher_or_guardian_scope(self):
        Student.objects.update(category="FEDERADA")
        for person in (self.teacher, self.guardian):
            client = self.client_for(person)
            response = client.get("/api/alumnas/?page=1")
            self.assertEqual([item["id"] for item in response.data["results"]], [self.student.pk])
            self.assertEqual(response.data["results"][0]["category_name"], "Federada")
            self.assertEqual(client.get(f"/api/alumnas/{self.second.pk}/").status_code, 403)
            detail = client.get(f"/api/alumnas/{self.student.pk}/").data
            self.assertEqual(detail["category"], "FEDERADA")
            self.assertNotIn("can_assign_initial_category", detail)

    def test_history_describes_initial_category_with_server_actor_and_time(self):
        self.assign("PREPARACION")
        response = self.client_for(self.root).get(f"/api/alumnas/{self.student.pk}/historial/?page=1")
        event = response.data["results"][0]
        self.assertEqual(event["changes"], [{"field": "category", "before": None, "after": "Preparación"}])
        self.assertEqual(event["actor_username"], self.root.username)
        self.assertTrue(event["created_at_display"])

    def test_audit_failure_rolls_back_initial_assignment(self):
        with patch("club.student_category_views.record_initial_category", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError):
                self.assign()
        self.student.refresh_from_db()
        self.assertIsNone(self.student.category)
        self.assertEqual(self.student.revision, 0)

    def test_audit_failure_rolls_back_new_student_tutela_and_registration(self):
        with patch("club.student_registration_views.record_initial_category", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError):
                self.register()
        self.assertEqual(Student.objects.count(), 2)
        self.assertEqual(Guardianship.objects.count(), 2)
        self.assertFalse(StudentRegistration.objects.exists())


class StudentCategoryConcurrencyTests(CategoryFixtures, TransactionTestCase):
    def setUp(self):
        self.people()

    def together(self, actions):
        barrier = Barrier(2)
        def run(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, actions))

    def test_simultaneous_initial_assignments_do_not_overwrite_each_other(self):
        results = self.together([lambda: self.assign("INICIO").status_code,
                                 lambda: self.assign("FEDERADA").status_code])
        self.assertEqual(sorted(results), [200, 409])
        self.student.refresh_from_db()
        self.assertEqual(self.student.revision, 1)
        self.assertEqual(StudentChange.objects.filter(student=self.student).count(), 1)

    def test_simultaneous_registration_retries_create_one_complete_ficha(self):
        data = self.registration()
        results = self.together([lambda: self.register(data).status_code, lambda: self.register(data).status_code])
        self.assertEqual(sorted(results), [200, 201])
        self.assertEqual(StudentRegistration.objects.count(), 1)
        self.assertEqual(StudentChange.objects.count(), 1)
        self.assertEqual(Student.objects.filter(category="PREPARACION").count(), 1)
        self.assertEqual(Enrollment.objects.filter(student__studentregistration__isnull=False).count(), 1)
        self.assertEqual(EnrollmentChange.objects.count(), 1)
