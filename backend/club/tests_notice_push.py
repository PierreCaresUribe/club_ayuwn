from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
import time
from unittest.mock import Mock, patch
from uuid import uuid4

from django.db import close_old_connections, connection, connections, transaction
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AuthSession, NotificationDevice
from .firebase_client import FirebaseError
from .models import Notice, NoticePushDelivery
from .notice_push import dispatch, enqueue_notice, finish, claim, wake_worker
from .notice_push_job import JOB_PATH, signature
from .tests_training_sessions import SessionFixtures


@override_settings(NOTICE_PUSH_ENABLED=True)
class NoticePushTests(SessionFixtures, TransactionTestCase):
    def setUp(self):
        self.prepare_sessions()
        wake_patch = patch('club.notice_push.wake_worker')
        self.wake = wake_patch.start()
        self.addCleanup(wake_patch.stop)
        self.device = self.bind(self.guardian)

    def bind(self, user):
        now = timezone.now()
        session = AuthSession.objects.filter(user=user).first()
        return NotificationDevice.objects.create(id=uuid4(), session=session, fid='c'+uuid4().hex[:21],
            initiated_at=now-timedelta(seconds=1), registered_at=now, expires_at=now+timedelta(days=30))

    def publish_notice(self, **changes):
        response = self.client_for(self.root).post('/api/avisos/', {
            'request_id':str(uuid4()), 'scope':'group', 'group_id':self.a.pk,
            'title':'Título privado', 'body':'Contenido privado de las alumnas', **changes}, format='json')
        self.assertEqual(response.status_code, 201)
        return Notice.objects.get(pk=response.data['id'])

    def transport(self, **options):
        return patch('club.notice_push.FirebaseClient.from_settings', **options)

    def test_publish_snapshots_only_authorized_registered_devices_and_excludes_author(self):
        self.bind(self.root)
        teacher_device = self.bind(self.teacher)
        self.bind(self.other)
        notice = self.publish_notice()
        self.assertEqual(set(NoticePushDelivery.objects.filter(notice=notice).values_list('device_id', flat=True)),
                         {self.device.pk, teacher_device.pk})
        self.wake.assert_called_once_with()

    def test_retry_of_publication_and_enqueue_never_duplicate_delivery(self):
        notice = self.publish_notice()
        response = self.client_for(self.root).post('/api/avisos/', {
            'request_id':str(notice.request_id), 'scope':notice.scope, 'group_id':notice.group_id,
            'title':notice.title, 'body':notice.body}, format='json')
        self.assertEqual(response.status_code, 200)
        with transaction.atomic():
            enqueue_notice(notice)
        self.assertEqual(NoticePushDelivery.objects.count(), 1)

    def test_publication_rollback_discards_delivery_and_never_starts_sender(self):
        with self.assertRaises(ValueError):
            with transaction.atomic():
                self.publish_notice()
                self.wake.assert_not_called()
                raise ValueError('Rollback synthetic publication')
        self.assertFalse(Notice.objects.exists())
        self.assertFalse(NoticePushDelivery.objects.exists())
        self.wake.assert_not_called()

    def test_cancellation_queues_the_urgent_notice_for_affected_guardian(self):
        self.bind(self.other)
        row = self.session_fixture()
        self.assertEqual(self.cancel(row).status_code, 200)
        delivery = NoticePushDelivery.objects.get()
        self.assertEqual(delivery.device, self.device)
        self.assertTrue(delivery.notice.is_urgent)
        sender = Mock()
        def send(fid, **options):
            self.assertTrue(options['urgent'])
            return {'accepted':True, 'validation_only':False}
        sender.send_notice_signal.side_effect = send
        with self.transport(return_value=sender):
            self.assertEqual(dispatch()['accepted'], 1)

    def test_send_commits_claim_before_http_and_accepted_is_not_resent(self):
        self.publish_notice()
        def send(fid, *, event_key, urgent):
            self.assertFalse(connection.in_atomic_block)
            row = NoticePushDelivery.objects.get()
            self.assertEqual(row.state, 'processing')
            self.assertEqual((fid, event_key, urgent), (self.device.fid, row.pk.hex, False))
            return {'accepted':True, 'validation_only':False}
        with self.transport() as factory:
            factory.return_value.send_notice_signal.side_effect = send
            self.assertEqual(dispatch()['accepted'], 1)
            self.assertEqual(dispatch()['checked'], 0)
            factory.return_value.send_notice_signal.assert_called_once()
        row = NoticePushDelivery.objects.get()
        self.assertEqual((row.state, row.attempts), ('accepted', 1))

    def test_revoked_guardianship_suppresses_an_already_queued_delivery(self):
        self.publish_notice()
        self.link.revoked_at = timezone.now()
        self.link.save(update_fields=['revoked_at'])
        with self.transport() as factory:
            self.assertEqual(dispatch()['suppressed'], 1)
            factory.assert_not_called()

    def test_withdrawn_notice_is_not_sent(self):
        notice = self.publish_notice()
        notice.withdrawn_at, notice.withdrawn_by = timezone.now(), self.root
        notice.save(update_fields=['withdrawn_at', 'withdrawn_by'])
        with self.transport() as factory:
            self.assertEqual(dispatch()['suppressed'], 1)
            factory.assert_not_called()

    def test_revoked_session_disables_future_push(self):
        self.publish_notice()
        AuthSession.objects.filter(pk=self.device.session_id).update(revoked_at=timezone.now())
        with self.transport() as factory:
            self.assertEqual(dispatch()['suppressed'], 1)
            factory.assert_not_called()

    def test_disabled_device_disables_future_push(self):
        self.publish_notice()
        NotificationDevice.objects.filter(pk=self.device.pk).update(revoked_at=timezone.now())
        with self.transport() as factory:
            self.assertEqual(dispatch()['suppressed'], 1)
            factory.assert_not_called()

    def test_expired_access_token_alone_does_not_remove_valid_notification_consent(self):
        self.publish_notice()
        AuthSession.objects.filter(pk=self.device.session_id).update(expires_at=timezone.now()-timedelta(seconds=1))
        with self.transport() as factory:
            factory.return_value.send_notice_signal.return_value = {'accepted':True, 'validation_only':False}
            self.assertEqual(dispatch()['accepted'], 1)

    def test_current_teacher_assignment_is_rechecked(self):
        teacher_device = self.bind(self.teacher)
        self.publish_notice()
        NotificationDevice.objects.filter(pk=self.device.pk).update(revoked_at=timezone.now())
        self.assignment.revoked_at = timezone.now()
        self.assignment.save(update_fields=['revoked_at'])
        with self.transport() as factory:
            result = dispatch()
            self.assertEqual(result['suppressed'], 2)
            factory.assert_not_called()
        self.assertEqual(NoticePushDelivery.objects.get(device=teacher_device).state, 'suppressed')

    def test_permission_is_checked_again_after_claim_before_http(self):
        self.publish_notice()
        with patch('club.notice_push.current_destination', side_effect=[self.device, None]), self.transport() as factory:
            self.assertEqual(dispatch()['suppressed'], 1)
            factory.assert_not_called()

    def test_timeout_stays_pending_retries_are_bounded_and_do_not_leak_error_text(self):
        self.publish_notice()
        with self.transport() as factory:
            factory.return_value.send_notice_signal.side_effect = FirebaseError('send_unconfirmed')
            for attempt in range(1, 4):
                result = dispatch()
                row = NoticePushDelivery.objects.get()
                self.assertEqual(row.attempts, attempt)
                self.assertEqual(row.last_code, 'send_unconfirmed')
                self.assertEqual(result['failed' if attempt == 3 else 'pending'], 1)
                if attempt != 3:
                    self.assertGreater(row.available_at, timezone.now())
                    self.assertEqual(dispatch()['checked'], 0)
                    NoticePushDelivery.objects.filter(pk=row.pk).update(available_at=timezone.now())
            self.assertEqual(dispatch()['checked'], 0)
            self.assertEqual(factory.return_value.send_notice_signal.call_count, 3)

    def test_unregistered_installation_is_terminal_and_revokes_only_that_binding(self):
        self.publish_notice()
        with self.transport() as factory:
            factory.return_value.send_notice_signal.side_effect = FirebaseError('recipient_unregistered')
            self.assertEqual(dispatch()['failed'], 1)
        self.device.refresh_from_db()
        self.assertIsNotNone(self.device.revoked_at)

    def test_expired_delivery_is_suppressed(self):
        self.publish_notice()
        row = NoticePushDelivery.objects.get()
        NoticePushDelivery.objects.filter(pk=row.pk).update(created_at=timezone.now()-timedelta(days=2),
            expires_at=timezone.now()-timedelta(days=1))
        with self.transport() as factory:
            self.assertEqual(dispatch()['suppressed'], 1)
            factory.assert_not_called()

    def test_crashed_claim_can_be_recovered_and_late_worker_cannot_finish_new_claim(self):
        self.publish_notice()
        old = claim()
        NoticePushDelivery.objects.filter(pk=old.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        newer = claim()
        self.assertEqual(newer.attempts, 2)
        self.assertNotEqual(old.claim_token, newer.claim_token)
        self.assertEqual(finish(old, 'accepted'), 'superseded')
        self.assertEqual(finish(newer, 'accepted'), 'accepted')

    def test_concurrent_dispatchers_do_not_send_the_same_delivery(self):
        self.publish_notice()
        started, release = Event(), Event()
        def send(*args, **kwargs):
            self.assertFalse(connection.in_atomic_block)
            started.set()
            if not release.wait(10):
                raise AssertionError('Concurrent test did not release the sender')
            return {'accepted':True, 'validation_only':False}
        def worker():
            close_old_connections()
            try:
                return dispatch(limit=1)
            finally:
                connections.close_all()
        with self.transport() as factory, ThreadPoolExecutor(max_workers=1) as pool:
            factory.return_value.send_notice_signal.side_effect = send
            pending = pool.submit(worker)
            try:
                self.assertTrue(started.wait(10))
                self.assertEqual(dispatch(limit=1)['checked'], 0)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=15)['accepted'], 1)
            factory.return_value.send_notice_signal.assert_called_once()

    def test_dispatch_disabled_keeps_queue_without_contacting_firebase(self):
        self.publish_notice()
        with override_settings(NOTICE_PUSH_ENABLED=False), self.transport() as factory:
            self.assertEqual(dispatch()['checked'], 0)
            factory.assert_not_called()
        self.assertEqual(NoticePushDelivery.objects.get().state, 'pending')

    def test_rejects_dispatch_inside_transaction(self):
        with transaction.atomic(), self.assertRaises(RuntimeError):
            dispatch()

    def test_new_device_does_not_receive_old_notice(self):
        self.publish_notice()
        self.bind(self.guardian)
        self.assertEqual(NoticePushDelivery.objects.count(), 1)


@override_settings(MONTHLY_JOB_SECRET='scheduler-secret-for-notices-'+'x'*32, NOTICE_PUSH_ENABLED=False)
class NoticePushJobTests(TransactionTestCase):
    def call(self, data, *, key=None, stamp=None, secure=True, **headers):
        import json
        key = key or 'scheduler-secret-for-notices-'+'x'*32
        stamp = stamp or str(int(time.time()))
        body = json.dumps(data).encode()
        return APIClient().post(JOB_PATH, body, content_type='application/json', secure=secure,
            HTTP_X_CLUB_TIMESTAMP=stamp, HTTP_X_CLUB_SIGNATURE=signature(key, stamp, body), **headers)

    def test_unsigned_user_token_or_wrong_signature_cannot_send(self):
        self.assertEqual(APIClient().post(JOB_PATH, {'mode':'apply'}, format='json', secure=True).status_code, 403)
        self.assertEqual(self.call({'mode':'apply'}, key='wrong-key-'+'a'*32).status_code, 403)
        self.assertEqual(self.call({'mode':'apply'}, stamp=str(int(time.time())-600)).status_code, 403)
        self.assertEqual(self.call({'mode':'apply'}, secure=False).status_code, 403)

    def test_simulation_does_not_send_and_discloses_only_counters(self):
        with patch('club.notice_push_job.dispatch') as sender:
            response = self.call({'mode':'simulation'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Cache-Control'], 'no-store')
            self.assertEqual(set(response.data), {'mode','waiting','checked','accepted','pending','failed','suppressed','superseded'})
            sender.assert_not_called()

    def test_disabled_apply_and_arbitrary_recipient_are_rejected(self):
        self.assertEqual(self.call({'mode':'apply'}).status_code, 503)
        self.assertEqual(self.call({'mode':'apply', 'fid':'c'+'a'*21}).status_code, 400)

    @override_settings(NOTICE_PUSH_ENABLED=True)
    def test_enabled_apply_uses_only_server_queue(self):
        with patch('club.notice_push_job.dispatch', return_value=dict(
                checked=1, accepted=1, pending=0, failed=0, suppressed=0, superseded=0)) as sender:
            response = self.call({'mode':'apply'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data['accepted'], 1)
            sender.assert_called_once_with()


class PushWakeTests(SimpleTestCase):
    @override_settings(NOTICE_PUSH_ENABLED=False)
    def test_disabled_flag_never_starts_a_thread(self):
        with patch('club.notice_push.Thread') as thread:
            wake_worker()
            thread.assert_not_called()

    @override_settings(NOTICE_PUSH_ENABLED=True)
    def test_worker_is_daemon_and_only_started_after_commit(self):
        with patch('club.notice_push.Thread') as thread, patch('club.notice_push._worker_lock') as lock:
            lock.acquire.return_value = True
            wake_worker()
            self.assertTrue(thread.call_args.kwargs['daemon'])
            thread.return_value.start.assert_called_once_with()

    @override_settings(NOTICE_PUSH_ENABLED=True)
    def test_thread_failure_does_not_fail_publication(self):
        with patch('club.notice_push.Thread', side_effect=RuntimeError('synthetic')), patch('club.notice_push._worker_lock') as lock:
            lock.acquire.return_value = True
            wake_worker()
            lock.release.assert_called_once_with()
