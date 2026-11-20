"""HU03: initial enrollment only. No withdrawal, suspension or re-entry command yet."""
from config.time_display import format_club_datetime
from .models import Enrollment, EnrollmentChange, EnrollmentStatus


def create_initial_enrollment(actor, student):
    enrollment = Enrollment.objects.create(student=student)
    EnrollmentChange.objects.create(
        enrollment=enrollment, actor=actor, before_status=None, after_status=enrollment.status,
        effective_at=enrollment.starts_at, reason="Alta inicial de la alumna",
        origin=EnrollmentChange.Origin.REGISTRATION,
    )
    return enrollment


def enrollment_data(student):
    # Callers prefetch enrollments to avoid one query per student in the list.
    current = next((item for item in student.enrollments.all() if item.status != EnrollmentStatus.FINALIZED), None)
    return {"current_enrollment": None if current is None else {
        "id": str(current.pk), "status": current.status, "status_name": current.get_status_display(),
        "starts_at": current.starts_at.isoformat(), "starts_at_display": format_club_datetime(current.starts_at),
    }}
