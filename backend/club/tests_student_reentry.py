from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import User, UserRole
from .models import Enrollment, EnrollmentChange, Guardianship, ReentryConfirmation, Student, StudentChange, TeachingAssignment
from .tests_student_withdrawal import WithdrawalFixtures


class ReentryFixtures(WithdrawalFixtures):
    def prepare(self):
        self.people()
        self.student.category = "INTERMEDIO"; self.student.save(update_fields=["category"])
        self.previous = Enrollment.objects.get(student=self.student)
        self.link.can_pay = self.link.can_justify_absence = True
        self.link.save(update_fields=["can_pay", "can_justify_absence"])
        self.withdrawal_data = self.command()
        assert self.withdraw(self.withdrawal_data).status_code == 200
        self.student.refresh_from_db(); self.previous.refresh_from_db(); self.link.refresh_from_db()

    def reentry_data(self, **changes):
        return {"request_id": str(uuid4()), "revision": self.student.revision,
                "previous_enrollment_id": str(self.previous.pk), "guardian_id": self.guardian.pk,
                "group_id": self.a.pk, "category": "INTERMEDIO", "confirmed_by_id": self.teacher.pk,
                "confirmation_date": timezone.localdate().isoformat(), "confirmation_received": True,
                "reason": "Reincorporación al club", **changes}

    def reenter(self, data=None, person=None):
        return self.client_for(person or self.root).post(f"/api/alumnas/{self.student.pk}/reingreso/",
            data or self.reentry_data(), format="json")


class StudentReentryTests(ReentryFixtures, TestCase):
    def setUp(self):
        self.prepare()

    def test_reentry_preserves_ficha_and_old_period_and_records_external_confirmation(self):
        identity = self.student.public_id
        old_end = self.previous.ends_at
        before = timezone.now()
        response = self.reenter()
        self.assertEqual(response.status_code, 200)
        self.student.refresh_from_db(); self.previous.refresh_from_db()
        current = Enrollment.objects.get(student=self.student, status="habilitada")
        confirmation = ReentryConfirmation.objects.get(enrollment=current)
        self.assertNotEqual(current.pk, self.previous.pk)
        self.assertEqual(self.student.public_id, identity)
        self.assertEqual(Student.objects.count(), 2)
        self.assertEqual((self.previous.status, self.previous.ends_at), ("finalizada", old_end))
        self.assertGreaterEqual(current.starts_at, before)
        self.assertEqual(confirmation.confirmed_by, self.teacher)
        self.assertEqual(confirmation.recorded_by, self.root)
        self.assertEqual(confirmation.confirmation_date, timezone.localdate())
        self.assertGreaterEqual(confirmation.recorded_at, before)
        self.assertEqual(confirmation.source, "external")
        event = EnrollmentChange.objects.get(origin="reentry")
        self.assertIsNone(event.before_status)
        self.assertEqual(event.after_status, "habilitada")

    def test_new_tutela_does_not_restore_old_faculties_or_revoked_records(self):
        self.reenter()
        self.link.refresh_from_db()
        current = Guardianship.objects.get(student=self.student, revoked_at__isnull=True)
        self.assertNotEqual(current.pk, self.link.pk)
        self.assertIsNotNone(self.link.revoked_at)
        self.assertTrue(current.can_view)
        self.assertFalse(current.can_pay)
        self.assertFalse(current.can_justify_absence)

    def test_revalidated_guardian_gets_access_and_previous_guardian_does_not(self):
        self.assertEqual(self.reenter(self.reentry_data(guardian_id=self.other.pk)).status_code, 200)
        path = f"/api/alumnas/{self.student.pk}/"
        self.assertEqual(self.client_for(self.other).get(path).status_code, 200)
        self.assertEqual(self.client_for(self.guardian).get(path).status_code, 403)
        self.assertEqual(self.client_for(self.teacher).get(path).status_code, 200)

    def test_group_and_category_follow_external_confirmation_without_old_group_access(self):
        teacher = User.objects.create(username="fernanda.lagos", role=UserRole.TEACHER, password="!")
        TeachingAssignment.objects.create(teacher=teacher, group=self.b, starts_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.reenter(self.reentry_data(group_id=self.b.pk, category="FEDERADA", confirmed_by_id=teacher.pk)).status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual((self.student.current_group, self.student.category), (self.b, "FEDERADA"))
        self.assertEqual(self.client_for(self.teacher).get(f"/api/alumnas/{self.student.pk}/").status_code, 403)
        confirmation = ReentryConfirmation.objects.get()
        self.assertEqual((confirmation.confirmed_by, confirmation.category, confirmation.group), (teacher, "FEDERADA", self.b))

    def test_missing_confirmation_or_future_date_prevents_completion(self):
        for changes in ({"confirmation_received": False}, {"confirmation_date": (timezone.localdate()+timedelta(days=1)).isoformat()}):
            self.assertEqual(self.reenter(self.reentry_data(**changes)).status_code, 400)
        for field in ("confirmed_by_id", "confirmation_date", "confirmation_received", "category"):
            data = self.reentry_data(); del data[field]
            self.assertEqual(self.reenter(data).status_code, 400)
        self.assertFalse(ReentryConfirmation.objects.exists())
        self.assertFalse(Enrollment.objects.filter(student=self.student, status="habilitada").exists())

    def test_declared_date_is_distinct_from_actual_server_registration_time(self):
        declared = timezone.localdate() - timedelta(days=30)
        self.assertEqual(self.reenter(self.reentry_data(confirmation_date=declared.isoformat())).status_code, 200)
        confirmation = ReentryConfirmation.objects.get()
        self.assertEqual(confirmation.confirmation_date, declared)
        self.assertGreater(confirmation.recorded_at.date(), declared)

    def test_inactive_guardian_or_teacher_and_revoked_assignment_are_rejected(self):
        self.guardian.is_active=False; self.guardian.save(update_fields=["is_active"])
        self.assertEqual(self.reenter().status_code, 400)
        self.guardian.is_active=True; self.guardian.save(update_fields=["is_active"])
        self.teacher.is_active=False; self.teacher.save(update_fields=["is_active"])
        self.assertEqual(self.reenter().status_code, 400)
        self.teacher.is_active=True; self.teacher.save(update_fields=["is_active"])
        self.assignment.revoked_at=timezone.now(); self.assignment.save(update_fields=["revoked_at"])
        self.assertEqual(self.reenter().status_code, 400)

    def test_teacher_must_be_teacher_with_current_assignment_in_selected_group(self):
        self.assertEqual(self.reenter(self.reentry_data(confirmed_by_id=self.root.pk)).status_code, 400)
        self.assertEqual(self.reenter(self.reentry_data(group_id=self.b.pk)).status_code, 400)

    def test_retries_are_idempotent_and_payload_changes_rejected(self):
        data = self.reentry_data()
        first = self.reenter(data)
        self.assertEqual(self.reenter(data).data, first.data)
        self.assertEqual(self.reenter({**data, "category": "INICIO"}).status_code, 409)
        self.assertEqual(Enrollment.objects.filter(student=self.student).count(), 2)
        self.assertEqual(ReentryConfirmation.objects.count(), 1)

    def test_stale_revision_wrong_previous_period_or_active_enrollment_rejected(self):
        self.assertEqual(self.reenter(self.reentry_data(revision=7)).status_code, 409)
        self.assertEqual(self.reenter(self.reentry_data(previous_enrollment_id=str(Enrollment.objects.get(student=self.second).pk))).status_code, 409)
        self.reenter()
        self.student.refresh_from_db()
        self.assertEqual(self.reenter().status_code, 409)

    def test_only_active_admin_can_access_reentry(self):
        path = f"/api/alumnas/{self.student.pk}/reingreso/"
        for person in (self.teacher, self.guardian):
            self.assertEqual(self.reenter(person=person).status_code, 403)
            self.assertEqual(self.client_for(person).get(path).status_code, 403)
        self.assertEqual(APIClient().post(path, self.reentry_data(), format="json").status_code, 401)
        self.root.is_active=False; self.root.save(update_fields=["is_active"])
        self.assertEqual(self.reenter().status_code, 401)

    def test_forged_actor_times_faculties_or_uuid_rejected(self):
        for field in ("recorded_by_id", "recorded_at", "starts_at", "can_pay", "public_id", "source"):
            self.assertEqual(self.reenter(self.reentry_data(**{field: "forged"})).status_code, 400)

    def test_failure_after_confirmation_rolls_back_all_new_data_and_access(self):
        with patch("club.student_reentry_views.StudentChange.objects.create", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError):
                self.reenter(self.reentry_data(category="FEDERADA", guardian_id=self.other.pk))
        self.student.refresh_from_db()
        self.assertEqual(self.student.category, "INTERMEDIO")
        self.assertFalse(ReentryConfirmation.objects.exists())
        self.assertFalse(EnrollmentChange.objects.filter(origin="reentry").exists())
        self.assertFalse(Guardianship.objects.filter(student=self.student, revoked_at__isnull=True).exists())
        self.assertFalse(Enrollment.objects.filter(student=self.student, status="habilitada").exists())

    def test_old_withdrawal_receipt_does_not_close_new_enrollment_and_commands_do_not_collide(self):
        data = self.reentry_data()
        self.reenter(data)
        self.assertEqual(self.withdraw(self.withdrawal_data).status_code, 200)
        current = Enrollment.objects.get(student=self.student, status="habilitada")
        self.assertEqual(self.withdraw({"request_id": data["request_id"], "enrollment_id": str(current.pk),
                                      "revision": 2, "reason": "Retiro posterior"}).status_code, 409)
        self.assertEqual(self.reenter({**data, "request_id": self.withdrawal_data["request_id"]}).status_code, 409)
        self.assertEqual(Enrollment.objects.get(pk=current.pk).status, "habilitada")

    def test_options_and_history_distinguish_external_confirmation(self):
        options = self.client_for(self.root).get(f"/api/alumnas/{self.student.pk}/reingreso/").data
        self.assertEqual(options["today"], timezone.localdate().isoformat())
        self.assertIn(self.a.pk, options["teachers"][0]["group_ids"])
        self.reenter()
        history = self.client_for(self.root).get(f"/api/alumnas/{self.student.pk}/historial/?page=1").data["results"][0]
        confirmation = next(item for item in history["changes"] if item["field"] == "confirmation")
        self.assertIn("Natalia", confirmation["after"])
        self.assertIn("externa", confirmation["reason"])


class StudentReentryConcurrencyTests(ReentryFixtures, TransactionTestCase):
    def setUp(self):
        self.prepare()

    def together(self, first, second):
        barrier=Barrier(2)
        def run(data):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.reenter(data).status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, (first, second)))

    def test_simultaneous_retries_create_one_new_period_and_confirmation(self):
        data=self.reentry_data()
        self.assertEqual(self.together(data, data), [200, 200])
        self.assertEqual(ReentryConfirmation.objects.count(), 1)
        self.assertEqual(Enrollment.objects.filter(student=self.student, status="habilitada").count(), 1)
        self.assertEqual(Guardianship.objects.filter(student=self.student, revoked_at__isnull=True).count(), 1)

    def test_two_different_requests_cannot_create_two_open_periods(self):
        self.assertEqual(sorted(self.together(self.reentry_data(), self.reentry_data())), [200, 409])
        self.assertEqual(ReentryConfirmation.objects.count(), 1)
