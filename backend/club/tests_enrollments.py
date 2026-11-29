from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import UUID

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from .enrollments import create_initial_enrollment
from .models import Enrollment, EnrollmentChange, Guardianship, Student, StudentChange, StudentGroupPeriod, StudentRegistration
from .tests_student_categories import CategoryFixtures


class EnrollmentTests(CategoryFixtures, TestCase):
    def setUp(self):
        self.people()
        StudentGroupPeriod.objects.all().delete()
        Enrollment.objects.all().delete()

    def test_new_registration_creates_complete_enrollment_and_server_audit(self):
        before = timezone.now()
        response = self.register()
        self.assertEqual(response.status_code, 201)
        student = Student.objects.get(pk=response.data["id"])
        enrollment = Enrollment.objects.get(student=student)
        change = EnrollmentChange.objects.get(enrollment=enrollment)
        self.assertIsInstance(student.public_id, UUID)
        self.assertIsInstance(enrollment.pk, UUID)
        self.assertEqual(enrollment.status, "habilitada")
        self.assertGreaterEqual(enrollment.starts_at, before)
        self.assertIsNone(enrollment.ends_at)
        self.assertEqual(change.actor, self.root)
        self.assertEqual(change.effective_at, enrollment.starts_at)
        self.assertEqual((change.before_status, change.after_status, change.origin), (None, "habilitada", "registration"))
        self.assertTrue(change.reason)
        self.assertEqual(student.current_group, self.b)

    def test_registration_retry_does_not_create_second_enrollment(self):
        data = self.registration()
        first = self.register(data)
        self.assert_registration_replay(first,self.register(data))
        self.assertEqual(Enrollment.objects.count(), 1)
        self.assertEqual(EnrollmentChange.objects.count(), 1)

    def test_enrollment_audit_failure_rolls_back_entire_registration(self):
        with patch("club.enrollments.EnrollmentChange.objects.create", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError):
                self.register()
        self.assertEqual(Student.objects.count(), 2)
        self.assertEqual(Guardianship.objects.count(), 2)
        for model in (Enrollment, EnrollmentChange, StudentChange, StudentRegistration):
            self.assertFalse(model.objects.exists())

    def test_database_rejects_two_non_finalized_enrollments(self):
        create_initial_enrollment(self.root, self.student)
        for status in ("habilitada", "suspendida"):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Enrollment.objects.create(student=self.student, status=status)

    def test_period_and_status_constraints_reject_incoherent_records(self):
        now = timezone.now()
        for changes in ({"status": "inventada"}, {"status": "finalizada"},
                        {"ends_at": now}, {"status": "finalizada", "ends_at": now - timedelta(days=1)}):
            with self.subTest(changes=changes), self.assertRaises(IntegrityError), transaction.atomic():
                Enrollment.objects.create(student=self.student, starts_at=now, **changes)

    def test_old_finalized_period_and_new_period_can_share_same_ficha(self):
        now = timezone.now()
        Enrollment.objects.create(student=self.student, status="finalizada", starts_at=now - timedelta(days=1), ends_at=now)
        Enrollment.objects.create(student=self.student, starts_at=now)
        self.assertEqual(Enrollment.objects.filter(student=self.student).count(), 2)
        self.assertEqual(Student.objects.filter(pk=self.student.pk).count(), 1)

    def test_enrollment_data_does_not_expand_tutela_or_group_access(self):
        enrollment = create_initial_enrollment(self.root, self.student)
        for person in (self.root, self.teacher, self.guardian):
            detail = self.client_for(person).get(f"/api/alumnas/{self.student.pk}/")
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.data["current_enrollment"]["id"], str(enrollment.pk))
            self.assertEqual(detail.data["current_enrollment"]["status_name"], "Habilitada")
            self.assertTrue(detail.data["current_enrollment"]["starts_at_display"])
        self.assertEqual(self.client_for(self.other).get(f"/api/alumnas/{self.student.pk}/").status_code, 403)

    def test_external_status_dates_actor_and_uuid_are_not_accepted(self):
        for field, value in (("status", "finalizada"), ("starts_at", "2000-01-01"),
                             ("public_id", str(self.student.public_id)), ("actor", self.teacher.pk)):
            self.assertEqual(self.register(self.registration(**{field: value})).status_code, 400)
            self.assertEqual(self.client_for(self.root).patch(f"/api/alumnas/{self.student.pk}/",
                {"revision": 0, field: value}, format="json").status_code, 400)
        self.assertFalse(Enrollment.objects.exists())

    def test_permanent_uuid_survives_name_changes_and_enrollment_protects_ficha(self):
        identifier = self.student.public_id
        create_initial_enrollment(self.root, self.student)
        result = self.client_for(self.root).patch(f"/api/alumnas/{self.student.pk}/",
            {"revision": 0, "display_name": "Emilia Rojas Solís (corregido)"}, format="json")
        self.assertEqual(result.status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.public_id, identifier)
        self.assertNotEqual(self.second.public_id, identifier)
        with self.assertRaises(ProtectedError):
            self.student.delete()

    def test_registration_event_requires_actor_and_nonempty_reason(self):
        enrollment = create_initial_enrollment(self.root, self.student)
        for changes in ({"actor": None}, {"reason": ""}, {"origin": "initialization"}):
            data = {"enrollment": enrollment, "actor": self.root, "before_status": None,
                    "after_status": "habilitada", "effective_at": enrollment.starts_at,
                    "reason": "Registro de prueba", "origin": "registration", **changes}
            with self.assertRaises(IntegrityError), transaction.atomic():
                EnrollmentChange.objects.create(**data)


class EnrollmentConcurrencyTests(CategoryFixtures, TransactionTestCase):
    def setUp(self):
        self.people()
        StudentGroupPeriod.objects.all().delete()
        Enrollment.objects.all().delete()

    def test_database_serializes_two_simultaneous_open_enrollments(self):
        barrier = Barrier(2)
        def run(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    Enrollment.objects.create(student_id=self.student.pk)
                    return "created"
                except IntegrityError:
                    return "rejected"
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, (0, 1)))
        self.assertEqual(sorted(results), ["created", "rejected"])
        self.assertEqual(Enrollment.objects.filter(student=self.student).count(), 1)
