from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User, UserRole
from .models import Notice
from .tests_notices import NoticeFixtures


class WithdrawalFixtures(NoticeFixtures):
    def withdrawals(self):
        self.people()
        self.own = Notice.objects.create(author=self.teacher, request_id=uuid4(), scope="group", group=self.a,
                                         title="Entrenamiento del grupo mañana", body="Recuerden llevar agua.")
        self.admin_group = self.fixture_notice(self.a)
        self.general = self.fixture_notice()

    def withdraw(self, actor, notice, data=None):
        return self.client_for(actor).post(f"/api/avisos/{notice.pk}/retirar/",
                                           data if data is not None else {"reason": "Publicación por error"}, format="json")


class NoticeWithdrawalTests(WithdrawalFixtures, TestCase):
    def setUp(self):
        self.withdrawals()

    def test_teacher_can_withdraw_own_notice_preserving_original_and_audit(self):
        original = (self.own.pk, self.own.author_id, self.own.body, self.own.created_at)
        self.assertEqual(self.withdraw(self.teacher, self.own).status_code, 204)
        self.own.refresh_from_db()
        self.assertEqual((self.own.pk, self.own.author_id, self.own.body, self.own.created_at), original)
        self.assertEqual(self.own.withdrawn_by, self.teacher)
        self.assertGreaterEqual(self.own.withdrawn_at, self.own.created_at)
        self.assertEqual(self.own.withdrawal_reason, "Publicación por error")

    def test_teacher_cannot_withdraw_admin_or_another_teachers_notice(self):
        other_teacher = User.objects.create(username="fernanda.lagos", role=UserRole.TEACHER, password="!")
        foreign = Notice.objects.create(author=other_teacher, request_id=uuid4(), scope="group", group=self.a,
                                        title="Otra docente", body="Información del grupo.")
        for notice in (self.admin_group, self.general, foreign):
            with self.subTest(notice=notice.pk):
                self.assertEqual(self.withdraw(self.teacher, notice).status_code, 403)
                notice.refresh_from_db()
                self.assertIsNone(notice.withdrawn_at)

    def test_admin_can_withdraw_all_authors_and_scopes(self):
        for notice in (self.own, self.admin_group, self.general):
            self.assertEqual(self.withdraw(self.root, notice).status_code, 204)
            notice.refresh_from_db()
            self.assertEqual(notice.withdrawn_by, self.root)
        self.assertEqual(Notice.objects.count(), 3)

    def test_guardian_cannot_withdraw_any_notice(self):
        for notice in (self.own, self.admin_group, self.general):
            self.assertEqual(self.withdraw(self.guardian, notice).status_code, 403)
        self.assertFalse(Notice.objects.filter(withdrawn_at__isnull=False).exists())

    def test_capability_flags_match_each_role_and_ownership(self):
        for person, allowed in ((self.root, {str(n.pk) for n in (self.own, self.admin_group, self.general)}),
                                (self.teacher, {str(self.own.pk)}), (self.guardian, set())):
            with self.subTest(person=person.pk):
                items = self.client_for(person).get("/api/avisos/").json()["results"]
                self.assertEqual({item["id"] for item in items if item["can_withdraw"]}, allowed)

    def test_withdrawal_retry_does_not_replace_first_actor_time_or_reason(self):
        self.withdraw(self.teacher, self.own)
        self.own.refresh_from_db()
        original = (self.own.withdrawn_by_id, self.own.withdrawn_at, self.own.withdrawal_reason)
        self.assertEqual(self.withdraw(self.root, self.own, {"reason": "Otro motivo"}).status_code, 204)
        self.own.refresh_from_db()
        self.assertEqual((self.own.withdrawn_by_id, self.own.withdrawn_at, self.own.withdrawal_reason), original)

    def test_publication_retry_does_not_revive_withdrawn_notice(self):
        self.withdraw(self.teacher, self.own)
        data = self.payload(request_id=str(self.own.request_id), title=self.own.title, body=self.own.body)
        self.assertEqual(self.publish(self.teacher, data).status_code, 409)
        self.own.refresh_from_db()
        self.assertIsNotNone(self.own.withdrawn_at)
        self.assertEqual(Notice.objects.count(), 3)

    def test_revoked_assignment_blocks_teacher_withdrawal(self):
        self.assignment.revoked_at = timezone.now()
        self.assignment.save()
        self.assertEqual(self.withdraw(self.teacher, self.own).status_code, 403)
        self.assertEqual(self.withdraw(self.root, self.own).status_code, 204)

    def test_inactive_and_anonymous_requests_are_rejected(self):
        self.teacher.is_active = False
        self.teacher.save()
        self.assertEqual(self.withdraw(self.teacher, self.own).status_code, 401)
        self.assertEqual(APIClient().post(f"/api/avisos/{self.own.pk}/retirar/", {}, format="json").status_code, 401)
        self.own.refresh_from_db()
        self.assertIsNone(self.own.withdrawn_at)

    def test_cannot_supply_withdrawal_actor_time_or_oversized_reason(self):
        for data in ({"withdrawn_by": self.root.pk}, {"withdrawn_at": "2000-01-01T00:00:00Z"}, {"reason": "a" * 301}):
            self.assertEqual(self.withdraw(self.teacher, self.own, data).status_code, 400)
        self.own.refresh_from_db()
        self.assertIsNone(self.own.withdrawn_at)

    def test_database_requires_complete_chronological_withdrawal(self):
        for changes in ({"withdrawn_at": timezone.now()}, {"withdrawn_by": self.root},
                        {"withdrawn_at": self.own.created_at - timedelta(seconds=1), "withdrawn_by": self.root}):
            with self.subTest(fields=list(changes)), self.assertRaises(IntegrityError), transaction.atomic():
                Notice.objects.filter(pk=self.own.pk).update(**changes)

    def test_withdrawn_notice_leaves_list_and_cannot_be_opened(self):
        self.withdraw(self.teacher, self.own)
        for person in (self.root, self.teacher, self.guardian):
            client = self.client_for(person)
            self.assertNotIn(str(self.own.pk), {item["id"] for item in client.get("/api/avisos/").json()["results"]})
            self.assertEqual(client.get(f"/api/avisos/{self.own.pk}/").status_code, 403)


class NoticeWithdrawalConcurrencyTests(WithdrawalFixtures, TransactionTestCase):
    def setUp(self):
        self.withdrawals()

    def run_together(self, first, second):
        barrier = Barrier(2)
        def run(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action().status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as executor:
            return list(executor.map(run, (first, second)))

    def test_simultaneous_teacher_and_admin_withdrawal_record_one_event(self):
        result = self.run_together(lambda: self.withdraw(self.teacher, self.own), lambda: self.withdraw(self.root, self.own))
        self.assertEqual(result, [204, 204])
        self.own.refresh_from_db()
        self.assertIn(self.own.withdrawn_by_id, {self.root.pk, self.teacher.pk})
        self.assertEqual(Notice.objects.count(), 3)

    def test_simultaneous_retry_and_withdrawal_never_revive_notice(self):
        data = self.payload(request_id=str(self.own.request_id), title=self.own.title, body=self.own.body)
        retry, withdrawal = self.run_together(lambda: self.publish(self.teacher, data), lambda: self.withdraw(self.root, self.own))
        self.assertIn(retry, (200, 409))
        self.assertEqual(withdrawal, 204)
        self.own.refresh_from_db()
        self.assertIsNotNone(self.own.withdrawn_at)
        self.assertEqual(Notice.objects.count(), 3)
