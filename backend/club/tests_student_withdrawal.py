from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Enrollment, EnrollmentChange, Guardianship, GuardianshipChange, Student, StudentChange, StudentGroupPeriod
from .tests_student_categories import CategoryFixtures


class WithdrawalFixtures(CategoryFixtures):
    def command(self, **changes):
        return {"request_id": str(uuid4()), "revision": 0,
                "enrollment_id": str(Enrollment.objects.get(student=self.student).pk),
                "reason": "Retiro voluntario de la actividad", **changes}

    def withdraw(self, data=None, person=None, student=None):
        return self.client_for(person or self.root).post(f"/api/alumnas/{(student or self.student).pk}/retirar/",
            data or self.command(), format="json")


class StudentWithdrawalTests(WithdrawalFixtures, TestCase):
    def setUp(self):
        self.people()

    def test_withdrawal_preserves_ficha_and_records_server_dates_actor_and_reason(self):
        original = (self.student.public_id, self.student.display_name, self.student.category, self.student.current_group_id)
        before = timezone.now()
        result = self.withdraw()
        self.assertEqual(result.status_code, 200)
        self.student.refresh_from_db(); self.link.refresh_from_db()
        enrollment = Enrollment.objects.get(student=self.student)
        self.assertEqual((self.student.public_id, self.student.display_name, self.student.category, self.student.current_group_id), original)
        self.assertEqual(enrollment.status, "finalizada")
        self.assertGreaterEqual(enrollment.ends_at, before)
        self.assertEqual(self.link.revoked_at, enrollment.ends_at)
        event = EnrollmentChange.objects.get(origin="withdrawal")
        self.assertEqual(event.actor, self.root)
        self.assertEqual(event.reason, "Retiro voluntario de la actividad")
        self.assertEqual((event.before_status, event.after_status), ("habilitada", "finalizada"))
        self.assertEqual(Student.objects.count(), 2)
        self.guardian.refresh_from_db()
        self.assertTrue(self.guardian.is_active)

    def test_existing_sessions_lose_student_access_without_losing_other_students(self):
        Guardianship.objects.create(student=self.second, guardian=self.guardian, kind="secondary", can_view=True)
        self.withdraw()
        for person in (self.teacher, self.guardian):
            client = self.client_for(person)
            self.assertEqual(client.get(f"/api/alumnas/{self.student.pk}/").status_code, 403)
            listed = client.get("/api/alumnas/").data
            self.assertNotIn(self.student.pk, {item["id"] for item in listed})
        self.assertEqual(self.client_for(self.guardian).get(f"/api/alumnas/{self.second.pk}/").status_code, 200)
        detail = self.client_for(self.root).get(f"/api/alumnas/{self.student.pk}/").data
        self.assertTrue(detail["is_withdrawn"])
        self.assertEqual(detail["last_enrollment"]["status"], "finalizada")
        self.assertIsNone(detail["current_enrollment"])
        self.assertFalse(detail["can_assign_initial_category"])
        self.assertFalse(detail["can_withdraw_enrollment"])

    def test_group_notices_do_not_remain_accessible_only_through_withdrawn_student(self):
        notice = self.fixture_notice(self.a)
        self.withdraw()
        self.assertEqual(self.client_for(self.guardian).get(f"/api/avisos/{notice.pk}/").status_code, 403)
        general = self.fixture_notice()
        self.assertEqual(self.client_for(self.guardian).get(f"/api/avisos/{general.pk}/").status_code, 200)

    def test_future_tutelas_are_revoked_without_rewriting_planned_dates(self):
        future = Guardianship.objects.create(student=self.student, guardian=self.other, kind="secondary",
            starts_at=timezone.now() + timedelta(days=1), can_view=True)
        original_start = future.starts_at
        self.withdraw()
        future.refresh_from_db()
        self.assertIsNotNone(future.revoked_at)
        self.assertEqual(future.starts_at, original_start)
        self.assertEqual(GuardianshipChange.objects.filter(action="revoked").count(), 2)

    def test_identical_retry_is_idempotent_and_changed_payload_is_rejected(self):
        data = self.command()
        first = self.withdraw(data)
        self.assertEqual(self.withdraw(data).data, first.data)
        self.assertEqual(self.withdraw({**data, "reason": "Otro motivo"}).status_code, 409)
        self.assertEqual(EnrollmentChange.objects.filter(origin="withdrawal").count(), 1)
        self.assertEqual(StudentChange.objects.count(), 1)
        self.assertEqual(GuardianshipChange.objects.count(), 1)

    def test_new_request_cannot_withdraw_finalized_enrollment_again(self):
        self.withdraw()
        instant = Enrollment.objects.get(student=self.student).ends_at
        self.assertEqual(self.withdraw(self.command(revision=1)).status_code, 409)
        self.assertEqual(Enrollment.objects.get(student=self.student).ends_at, instant)

    def test_only_active_admin_can_withdraw(self):
        for person in (self.teacher, self.guardian):
            self.assertEqual(self.withdraw(person=person).status_code, 403)
        self.assertEqual(APIClient().post(f"/api/alumnas/{self.student.pk}/retirar/", self.command()).status_code, 401)
        self.root.is_active = False; self.root.save(update_fields=["is_active"])
        self.assertEqual(self.withdraw().status_code, 401)

    def test_reason_and_strict_fields_validated_before_mutation(self):
        for reason in ("", "   ", "x" * 301):
            self.assertEqual(self.withdraw(self.command(reason=reason)).status_code, 400)
        for field in ("actor", "ends_at", "status"):
            self.assertEqual(self.withdraw(self.command(**{field: "forged"})).status_code, 400)
        self.assertEqual(Enrollment.objects.get(student=self.student).status, "habilitada")

    def test_stale_revision_or_foreign_enrollment_do_not_change_anything(self):
        self.assertEqual(self.withdraw(self.command(revision=7)).status_code, 409)
        self.assertEqual(self.withdraw(self.command(enrollment_id=str(Enrollment.objects.get(student=self.second).pk))).status_code, 409)
        self.assertFalse(EnrollmentChange.objects.exists())
        self.link.refresh_from_db(); self.assertIsNone(self.link.revoked_at)

    def test_withdrawn_ficha_cannot_be_edited_or_given_new_tutelas(self):
        self.withdraw()
        client = self.client_for(self.root)
        self.assertEqual(client.patch(f"/api/alumnas/{self.student.pk}/", {"revision": 1, "display_name": "Nuevo nombre"}, format="json").status_code, 409)
        self.assertEqual(client.post(f"/api/alumnas/{self.student.pk}/categoria-inicial/", {"revision": 1, "category": "INICIO"}, format="json").status_code, 409)
        self.assertEqual(client.post("/api/tutelas/", {"student_id": self.student.pk, "guardian_id": self.other.pk}, format="json").status_code, 409)
        self.assertEqual(client.post(f"/api/alumnas/{self.student.pk}/tutela-principal/",
            {"guardian_id": self.other.pk, "current_guardianship_id": self.link.pk}, format="json").status_code, 409)

    def test_failure_after_tutela_revocation_rolls_back_every_change(self):
        with patch("club.student_withdrawal_views.StudentChange.objects.create", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError):
                self.withdraw()
        self.assertEqual(Enrollment.objects.get(student=self.student).status, "habilitada")
        self.student.refresh_from_db(); self.link.refresh_from_db()
        self.assertEqual(self.student.revision, 0)
        self.assertIsNone(self.link.revoked_at)
        self.assertFalse(EnrollmentChange.objects.exists())
        self.assertFalse(GuardianshipChange.objects.exists())

    def test_receipt_cannot_be_reused_for_another_student(self):
        data = self.command()
        self.withdraw(data)
        self.assertEqual(self.withdraw(data, student=self.second).status_code, 409)
        self.assertEqual(Enrollment.objects.get(student=self.second).status, "habilitada")

    def test_history_is_admin_only_and_includes_reason(self):
        self.withdraw()
        path = f"/api/alumnas/{self.student.pk}/historial/?page=1"
        event = self.client_for(self.root).get(path).data["results"][0]
        self.assertEqual(event["changes"], [{"field": "enrollment", "before": "Habilitada", "after": "Finalizada", "reason": "Retiro voluntario de la actividad"}])
        self.assertTrue(event["created_at_display"])
        for person in (self.teacher, self.guardian):
            self.assertEqual(self.client_for(person).get(path).status_code, 403)

    def test_missing_enrollment_does_not_grant_ordinary_access(self):
        # Deliberately incomplete isolated fixture; real periods protect enrollment deletion.
        StudentGroupPeriod.objects.filter(student=self.student).delete()
        Enrollment.objects.filter(student=self.student).delete()
        for person in (self.teacher, self.guardian):
            self.assertEqual(self.client_for(person).get(f"/api/alumnas/{self.student.pk}/").status_code, 403)


class StudentWithdrawalConcurrencyTests(WithdrawalFixtures, TransactionTestCase):
    def setUp(self):
        self.people()

    def together(self, actions):
        barrier = Barrier(2)
        def run(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action().status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, actions))

    def test_simultaneous_retries_finalize_once(self):
        data = self.command()
        self.assertEqual(self.together([lambda: self.withdraw(data), lambda: self.withdraw(data)]), [200, 200])
        self.assertEqual(EnrollmentChange.objects.filter(origin="withdrawal").count(), 1)
        self.assertEqual(GuardianshipChange.objects.count(), 1)

    def test_concurrent_tutela_replacement_cannot_restore_access_after_withdrawal(self):
        data = self.command()
        def replace():
            return self.client_for(self.root).post(f"/api/alumnas/{self.student.pk}/tutela-principal/",
                {"guardian_id": self.other.pk, "current_guardianship_id": self.link.pk}, format="json")
        withdrawal, replacement = self.together([lambda: self.withdraw(data), replace])
        self.assertEqual(withdrawal, 200)
        self.assertIn(replacement, (201, 409))
        self.assertFalse(Guardianship.objects.filter(student=self.student, revoked_at__isnull=True).exists())
