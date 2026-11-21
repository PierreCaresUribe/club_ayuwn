"""HU03 enrollment summaries and guards; suspension policy remains pending."""
from rest_framework.exceptions import APIException
from config.time_display import format_club_datetime
from .models import Enrollment, EnrollmentChange, EnrollmentStatus
from .group_periods import open_group_period


class EnrollmentConflict(APIException):
    status_code = 409


def require_current_enrollment(student):
    if not Enrollment.objects.filter(student=student).exclude(status=EnrollmentStatus.FINALIZED).exists():
        raise EnrollmentConflict("La ficha no tiene una matrícula vigente.")


def create_initial_enrollment(actor, student):
    enrollment = Enrollment.objects.create(student=student)
    EnrollmentChange.objects.create(
        enrollment=enrollment, actor=actor, before_status=None, after_status=enrollment.status,
        effective_at=enrollment.starts_at, reason="Alta inicial de la alumna",
        origin=EnrollmentChange.Origin.REGISTRATION,
    )
    open_group_period(actor, student, enrollment, at=enrollment.starts_at,
                      reason="Alta inicial de la alumna", origin="registration")
    return enrollment


def enrollment_data(student):
    # Callers prefetch enrollments to avoid one query per student in the list.
    periods = list(student.enrollments.all())
    current = next((item for item in periods if item.status != EnrollmentStatus.FINALIZED), None)
    last = max(periods, key=lambda item: (item.starts_at, item.created_at, str(item.pk)), default=None)
    def describe(item):
        return None if item is None else {
            "id": str(item.pk), "status": item.status, "status_name": item.get_status_display(),
            "starts_at": item.starts_at.isoformat(), "starts_at_display": format_club_datetime(item.starts_at),
            "ends_at": item.ends_at.isoformat() if item.ends_at else None,
            "ends_at_display": format_club_datetime(item.ends_at) if item.ends_at else None,
        }
    return {"current_enrollment": describe(current), "last_enrollment": describe(last),
            "is_withdrawn": current is None and last is not None}
