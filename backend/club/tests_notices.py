from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from uuid import uuid4

from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthSession, User, UserRole
from accounts.tokens import issue_access_token
from .models import Enrollment, Guardianship, Notice, Student, StudentGroupPeriod, TeachingAssignment, TrainingGroup


class NoticeFixtures:
    def people(self):
        self.root = User.objects.create(username="administracion", role=UserRole.SUPER_ADMIN, password="!")
        self.teacher = User.objects.create(username="natalia.ferrada", first_name="Natalia", last_name="Ferrada Rivas", role=UserRole.TEACHER, password="!")
        self.guardian = User.objects.create(username="camila.solis", role=UserRole.GUARDIAN, password="!")
        self.other = User.objects.create(username="valentina.munoz", role=UserRole.GUARDIAN, password="!")
        self.a = TrainingGroup.objects.create(name="Grupo Mañana")
        self.b = TrainingGroup.objects.create(name="Grupo Tarde")
        self.student = Student.objects.create(display_name="Emilia Rojas Solís", current_group=self.a, birth_date=date(2014,6,10), contact_phone="+56900000000")
        self.second = Student.objects.create(display_name="Sofía Pérez Muñoz", current_group=self.b, birth_date=date(2015,7,11), contact_phone="+56900000001")
        Enrollment.objects.bulk_create([Enrollment(student=self.student), Enrollment(student=self.second)])
        StudentGroupPeriod.objects.bulk_create([
            StudentGroupPeriod(student_id=item.student_id, enrollment=item,
                group_id=self.student.current_group_id if item.student_id == self.student.pk else self.second.current_group_id,
                starts_at=item.starts_at, opened_by=self.root, origin="registration", start_reason="Datos ficticios de prueba")
            for item in Enrollment.objects.all()
        ])
        self.link = Guardianship.objects.create(student=self.student, guardian=self.guardian, kind="primary", can_view=True)
        Guardianship.objects.create(student=self.second, guardian=self.other, kind="primary", can_view=True)
        self.assignment = TeachingAssignment.objects.create(teacher=self.teacher, group=self.a, starts_at=timezone.now() - timedelta(days=1))
        self.tokens = {
            person.pk: issue_access_token(AuthSession.objects.create(user=person, expires_at=timezone.now() + timedelta(minutes=10)))
            for person in (self.root, self.teacher, self.guardian, self.other)
        }

    def client_for(self, person):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer " + self.tokens[person.pk])
        return client

    def payload(self, **changes):
        return {"request_id": str(uuid4()), "scope": "group", "group_id": self.a.pk,
                "title": "Entrenamiento del sábado", "body": "Recuerden llevar agua y llegar a la hora indicada.", **changes}

    def publish(self, person=None, data=None):
        return self.client_for(person or self.root).post("/api/avisos/", data or self.payload(), format="json")

    def fixture_notice(self, group=None):
        return Notice.objects.create(author=self.root, request_id=uuid4(), scope="group" if group else "general",
                                     group=group, title="Información del club", body="Contenido ficticio del aviso.")


class NoticeTests(NoticeFixtures, TestCase):
    def setUp(self):
        self.people()

    def test_root_can_publish_general_with_server_author_and_time(self):
        data = self.payload(scope="general")
        del data["group_id"]
        before = timezone.now()
        response = self.publish(data=data)
        self.assertEqual(response.status_code, 201)
        notice = Notice.objects.get()
        self.assertEqual(notice.author, self.root)
        self.assertEqual(response.data["author_name"], "Administración")
        self.assertIsNone(notice.group_id)
        self.assertGreaterEqual(notice.created_at, before)
        self.assertTrue(response.data["created_at_display"])
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_root_can_publish_for_one_group(self):
        self.assertEqual(self.publish(data=self.payload(group_id=self.b.pk)).status_code, 201)
        self.assertEqual(Notice.objects.get().group, self.b)

    def test_teacher_can_publish_only_to_current_groups(self):
        published = self.publish(self.teacher)
        self.assertEqual(published.status_code, 201)
        self.assertEqual(published.data["author_name"], "Natalia Ferrada Rivas")
        self.assertEqual(Notice.objects.get().author, self.teacher)
        self.assertEqual(self.publish(self.teacher, self.payload(group_id=self.b.pk)).status_code, 403)
        data = self.payload(scope="general")
        del data["group_id"]
        self.assertEqual(self.publish(self.teacher, data).status_code, 403)
        self.assertEqual(Notice.objects.count(), 1)

    def test_guardian_cannot_publish_or_obtain_publication_groups(self):
        self.assertEqual(self.publish(self.guardian).status_code, 403)
        options = self.client_for(self.guardian).get("/api/avisos/opciones/").json()
        self.assertEqual(options, {"can_publish": False, "can_publish_general": False, "groups": []})

    def test_teacher_options_include_only_assigned_groups(self):
        options = self.client_for(self.teacher).get("/api/avisos/opciones/").json()
        self.assertEqual(options["groups"], [{"id": self.a.pk, "name": self.a.name}])
        self.assertFalse(options["can_publish_general"])

    def test_list_and_detail_hide_other_group_content(self):
        general, own, foreign = self.fixture_notice(), self.fixture_notice(self.a), self.fixture_notice(self.b)
        for person in (self.guardian, self.teacher):
            with self.subTest(person=person.pk):
                client = self.client_for(person)
                self.assertEqual({item["id"] for item in client.get("/api/avisos/").json()["results"]}, {str(general.pk), str(own.pk)})
                response = client.get(f"/api/avisos/{foreign.pk}/")
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(foreign.body, response.content.decode())

    def test_root_can_read_all_scopes(self):
        for group in (None, self.a, self.b):
            self.fixture_notice(group)
        response = self.client_for(self.root).get("/api/avisos/")
        self.assertEqual(response.json()["count"], 3)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_revoking_consultation_or_guardianship_takes_effect_with_same_token(self):
        notice = self.fixture_notice(self.a)
        client = self.client_for(self.guardian)
        self.assertEqual(client.get(f"/api/avisos/{notice.pk}/").status_code, 200)
        self.link.can_view = False
        self.link.save()
        self.assertEqual(client.get(f"/api/avisos/{notice.pk}/").status_code, 403)
        self.link.can_view = True
        self.link.revoked_at = timezone.now()
        self.link.save()
        self.assertEqual(client.get("/api/avisos/").json()["count"], 0)

    def test_expired_future_and_revoked_assignments_do_not_grant_access(self):
        notice = self.fixture_notice(self.a)
        for changes in ({"ends_at": timezone.now() - timedelta(hours=1)},
                        {"starts_at": timezone.now() + timedelta(days=1)}, {"revoked_at": timezone.now()}):
            with self.subTest(changes=list(changes)):
                TeachingAssignment.objects.filter(pk=self.assignment.pk).update(
                    starts_at=timezone.now() - timedelta(days=1), ends_at=None, revoked_at=None,
                )
                TeachingAssignment.objects.filter(pk=self.assignment.pk).update(**changes)
                self.assertEqual(self.publish(self.teacher).status_code, 403)
                self.assertEqual(self.client_for(self.teacher).get(f"/api/avisos/{notice.pk}/").status_code, 403)

    def test_group_change_updates_guardian_visibility(self):
        old, new = self.fixture_notice(self.a), self.fixture_notice(self.b)
        self.student.current_group = self.b
        self.student.save()
        self.assertEqual({item["id"] for item in self.client_for(self.guardian).get("/api/avisos/").json()["results"]}, {str(new.pk)})
        self.assertEqual(self.client_for(self.guardian).get(f"/api/avisos/{old.pk}/").status_code, 403)

    def test_cannot_supply_author_time_or_notification_status(self):
        for key, value in (("author", self.other.pk), ("created_at", "2000-01-01T00:00:00Z"), ("notified", True)):
            with self.subTest(key=key):
                self.assertEqual(self.publish(data=self.payload(**{key: value})).status_code, 400)
        self.assertFalse(Notice.objects.exists())

    def test_scope_requires_exactly_its_group(self):
        missing = self.payload()
        del missing["group_id"]
        for data in (missing, self.payload(scope="general"), self.payload(scope="invalid")):
            self.assertEqual(self.publish(data=data).status_code, 400)

    def test_rejects_empty_or_oversized_text(self):
        for changes in ({"title": " "}, {"body": " "}, {"title": "a" * 121}, {"body": "a" * 2001}):
            self.assertEqual(self.publish(data=self.payload(**changes)).status_code, 400)
        self.assertFalse(Notice.objects.exists())

    def test_retry_is_idempotent(self):
        data = self.payload()
        first, second = self.publish(data=data), self.publish(data=data)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.data, second.data)
        self.assertEqual(Notice.objects.count(), 1)

    def test_conflicting_retry_does_not_overwrite_original(self):
        data = self.payload()
        self.publish(data=data)
        self.assertEqual(self.publish(data={**data, "body": "Otro contenido"}).status_code, 409)
        self.assertEqual(Notice.objects.get().body, data["body"])

    def test_retry_after_assignment_revocation_is_denied(self):
        data = self.payload()
        self.publish(self.teacher, data)
        self.assignment.revoked_at = timezone.now()
        self.assignment.save()
        self.assertEqual(self.publish(self.teacher, data).status_code, 403)
        self.assertEqual(Notice.objects.count(), 1)

    def test_inactive_account_token_is_rejected(self):
        self.teacher.is_active = False
        self.teacher.save()
        self.assertEqual(self.client_for(self.teacher).get("/api/avisos/").status_code, 401)

    def test_anonymous_requests_are_rejected(self):
        for url in ("/api/avisos/", "/api/avisos/opciones/", f"/api/avisos/{uuid4()}/"):
            self.assertEqual(APIClient().get(url).status_code, 401)

    def test_published_notice_cannot_be_edited_or_deleted_through_api(self):
        notice = self.fixture_notice(self.a)
        client = self.client_for(self.root)
        url = f"/api/avisos/{notice.pk}/"
        self.assertEqual(client.patch(url, {"body": "Cambiado"}, format="json").status_code, 405)
        self.assertEqual(client.delete(url).status_code, 405)
        notice.refresh_from_db()
        self.assertEqual(notice.body, "Contenido ficticio del aviso.")

    def test_database_rejects_inconsistent_scope(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notice.objects.create(author=self.root, request_id=uuid4(), scope="general", group=self.a, title="Inválido", body="Inválido")

    def test_list_is_paginated_and_ordered(self):
        for _ in range(23):
            self.fixture_notice()
        client = self.client_for(self.guardian)
        first, second = client.get("/api/avisos/").json(), client.get("/api/avisos/?page=2").json()
        self.assertEqual((first["count"], len(first["results"]), len(second["results"])), (23, 20, 3))
        self.assertFalse({item["id"] for item in first["results"]} & {item["id"] for item in second["results"]})


class NoticeConcurrencyTests(NoticeFixtures, TransactionTestCase):
    def test_simultaneous_retry_creates_one_publication(self):
        self.people()
        barrier, data = Barrier(2), self.payload()
        def send():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                response = self.client_for(self.root).post("/api/avisos/", data, format="json")
                return response.status_code, response.data["id"]
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as executor:
            a, b = list(executor.map(lambda _: send(), range(2)))
        self.assertEqual(sorted((a[0], b[0])), [200, 201])
        self.assertEqual(a[1], b[1])
        self.assertEqual(Notice.objects.count(), 1)
