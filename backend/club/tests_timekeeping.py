from datetime import datetime, timedelta, timezone as datetime_timezone

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from config.time_display import format_club_datetime, time_context
from .models import TeachingAssignment
from .teaching_assignment_views import ClubDateTimeField, assignment_status


class ClubTimeTests(SimpleTestCase):
    def test_display_uses_club_zone_and_respects_summer_time(self):
        summer = datetime(2026, 1, 15, 12, tzinfo=datetime_timezone.utc)
        winter = datetime(2026, 7, 15, 12, tzinfo=datetime_timezone.utc)
        self.assertEqual(format_club_datetime(summer), "15/01/2026 09:00:00")
        self.assertEqual(format_club_datetime(winter), "15/07/2026 08:00:00")
        other_zone = datetime_timezone(timedelta(hours=9))
        self.assertEqual(format_club_datetime(winter.astimezone(other_zone)), format_club_datetime(winter))
        self.assertIsNone(format_club_datetime(None))

    def test_calendar_reference_comes_from_server(self):
        now = datetime(2026, 1, 15, 12, tzinfo=datetime_timezone.utc)
        data = time_context(now)
        self.assertEqual(data["server_time"], "2026-01-15T12:00:00+00:00")
        self.assertEqual(data["server_time_local"], "2026-01-15T09:00:00")
        self.assertEqual(data["time_zone"], "America/Santiago")

    def test_assignment_status_uses_server_boundaries(self):
        start = datetime(2026, 1, 15, 12, tzinfo=datetime_timezone.utc)
        end = start + timedelta(hours=1)
        assignment = TeachingAssignment(starts_at=start, ends_at=end)
        self.assertEqual(assignment_status(assignment, start - timedelta(seconds=1)), "scheduled")
        self.assertEqual(assignment_status(assignment, start), "active")
        self.assertEqual(assignment_status(assignment, end), "finished")
        assignment.revoked_at = start
        self.assertEqual(assignment_status(assignment, end), "revoked")

    def test_calendar_input_is_club_time_and_existing_utc_input_is_preserved(self):
        field = ClubDateTimeField()
        local = field.run_validation("2026-01-15T10:00:00")
        utc = field.run_validation("2026-01-15T10:00:00Z")
        self.assertEqual(local.astimezone(datetime_timezone.utc).hour, 13)
        self.assertEqual(utc.astimezone(datetime_timezone.utc).hour, 10)

    def test_rejects_nonexistent_and_ambiguous_calendar_hours(self):
        field = ClubDateTimeField()
        for value in ("2026-09-06T00:30:00", "2026-04-04T23:30:00"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    field.run_validation(value)
