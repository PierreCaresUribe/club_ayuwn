from datetime import timedelta
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthSession, NotificationDevice
from .models import NoticeRead, NoticePushDelivery
from .tests_training_sessions import SessionFixtures


class NoticeReadTests(SessionFixtures, TestCase):
    def setUp(self):
        self.prepare_sessions()

    def count_for(self, user):
        response = self.client_for(user).get('/api/avisos/no-leidos/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        return response.data['unread_count']

    def read(self, user, notice, **data):
        return self.client_for(user).post(f'/api/avisos/{notice.pk}/leer/', data, format='json')

    def receipt(self, notice, user=None):
        now = timezone.now()
        session = AuthSession.objects.filter(user=user or self.guardian).first()
        device = NotificationDevice.objects.create(id=uuid4(), session=session, fid='c'+uuid4().hex[:21],
            initiated_at=now-timedelta(seconds=1), registered_at=now, expires_at=now+timedelta(days=30))
        return NoticePushDelivery.objects.create(notice=notice, device=device, available_at=now,
            expires_at=now+timedelta(hours=24))

    def open_receipt(self, user, row):
        return self.client_for(user).get(f'/api/avisos/notificaciones/{row.pk}/')

    def test_unread_count_is_scoped_to_current_groups_and_ignores_own_publications(self):
        self.fixture_notice(self.a)
        self.fixture_notice(self.b)
        self.fixture_notice()
        self.assertEqual(self.count_for(self.guardian), 2)
        self.assertEqual(self.count_for(self.other), 2)
        self.assertEqual(self.count_for(self.teacher), 2)
        self.assertEqual(self.count_for(self.root), 0)

    def test_read_is_per_account_idempotent_and_keeps_first_read_timestamp(self):
        notice = self.fixture_notice()
        first = self.read(self.guardian, notice)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data, {'id':str(notice.pk), 'is_read':True})
        at = NoticeRead.objects.get().read_at
        self.assertEqual(self.read(self.guardian, notice).status_code, 200)
        self.assertEqual(NoticeRead.objects.count(), 1)
        self.assertEqual(NoticeRead.objects.get().read_at, at)
        self.assertEqual(self.count_for(self.guardian), 0)
        self.assertEqual(self.count_for(self.other), 1)

    def test_listing_counting_resolving_and_getting_detail_never_mark_as_read(self):
        notice = self.fixture_notice()
        row = self.receipt(notice)
        api = self.client_for(self.guardian)
        feed = api.get('/api/avisos/').data['results']
        self.assertFalse(feed[0]['is_read'])
        self.assertFalse(api.get(f'/api/avisos/{notice.pk}/').data['is_read'])
        self.assertEqual(self.open_receipt(self.guardian, row).status_code, 200)
        self.assertEqual(self.count_for(self.guardian), 1)
        self.assertFalse(NoticeRead.objects.exists())

    def test_revoked_tutela_cannot_mark_read_or_resolve_previous_push(self):
        notice = self.fixture_notice(self.a)
        row = self.receipt(notice)
        self.link.revoked_at = timezone.now()
        self.link.save(update_fields=['revoked_at'])
        self.assertEqual(self.count_for(self.guardian), 0)
        self.assertEqual(self.read(self.guardian, notice).status_code, 403)
        self.assertEqual(self.open_receipt(self.guardian, row).status_code, 403)
        self.assertFalse(NoticeRead.objects.exists())

    def test_withdrawn_notice_is_excluded_and_receipt_rechecks_it(self):
        notice = self.fixture_notice()
        row = self.receipt(notice)
        notice.withdrawn_at, notice.withdrawn_by = timezone.now(), self.root
        notice.save(update_fields=['withdrawn_at','withdrawn_by'])
        self.assertEqual(self.count_for(self.guardian), 0)
        self.assertEqual(self.read(self.guardian, notice).status_code, 403)
        self.assertEqual(self.open_receipt(self.guardian, row).status_code, 403)

    def test_another_account_cannot_resolve_a_receipt_even_if_it_can_read_general_notice(self):
        notice = self.fixture_notice()
        row = self.receipt(notice)
        self.assertEqual(self.open_receipt(self.other, row).status_code, 403)
        self.assertEqual(self.open_receipt(self.root, row).status_code, 403)
        self.assertEqual(self.open_receipt(self.guardian, row).data['id'], str(notice.pk))

    def test_same_account_can_reopen_after_original_api_token_expires_and_device_is_rebound(self):
        notice = self.fixture_notice()
        row = self.receipt(notice)
        # The new API session is independently authenticated. The receipt's old
        # notification binding need not remain active to authorize this account.
        row.device.revoked_at = timezone.now()
        row.device.save(update_fields=['revoked_at'])
        self.assertEqual(self.open_receipt(self.guardian, row).status_code, 200)

    def test_current_teacher_permission_is_required_after_push(self):
        notice = self.fixture_notice(self.a)
        row = self.receipt(notice, self.teacher)
        self.assignment.revoked_at = timezone.now()
        self.assignment.save(update_fields=['revoked_at'])
        self.assertEqual(self.read(self.teacher, notice).status_code, 403)
        self.assertEqual(self.open_receipt(self.teacher, row).status_code, 403)

    def test_api_requires_login_and_rejects_forged_read_owner_or_time(self):
        notice = self.fixture_notice()
        row = self.receipt(notice)
        for path in ('/api/avisos/no-leidos/', f'/api/avisos/notificaciones/{row.pk}/'):
            self.assertEqual(APIClient().get(path).status_code, 401)
        self.assertEqual(APIClient().post(f'/api/avisos/{notice.pk}/leer/', {}, format='json').status_code, 401)
        self.assertEqual(self.read(self.guardian, notice, user_id=self.other.pk).status_code, 400)
        self.assertFalse(NoticeRead.objects.exists())

    def test_cancellation_notice_counts_only_for_affected_guardians(self):
        row = self.session_fixture()
        self.assertEqual(self.cancel(row).status_code, 200)
        self.assertEqual(self.count_for(self.guardian), 1)
        self.assertEqual(self.count_for(self.other), 0)

    def test_counter_counts_beyond_first_page(self):
        for _ in range(23):
            self.fixture_notice()
        self.assertEqual(self.count_for(self.guardian), 23)
        self.assertEqual(len(self.client_for(self.guardian).get('/api/avisos/').data['results']), 20)
