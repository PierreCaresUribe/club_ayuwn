"""Server-timed membership intervals; callers hold the student row lock."""
from rest_framework.exceptions import APIException
from django.db.models import Q
from .models import EnrollmentStatus, StudentGroupPeriod


class GroupPeriodConflict(APIException):
    status_code = 409


def open_group_period(actor, student, enrollment, *, at, reason, origin, group_id=None):
    group_id = group_id if group_id is not None else student.current_group_id
    if not group_id or enrollment.student_id != student.pk or enrollment.status == EnrollmentStatus.FINALIZED or at < enrollment.starts_at:
        raise GroupPeriodConflict("Revisa la matrícula y el grupo antes de continuar.")
    periods = StudentGroupPeriod.objects.filter(student=student)
    if periods.filter(ends_at__isnull=True).exists() or periods.filter(ends_at__gt=at).exists():
        raise GroupPeriodConflict("La pertenencia al grupo cambió o tiene fechas incompatibles. Recarga la ficha.")
    return StudentGroupPeriod.objects.create(student=student, enrollment=enrollment, group_id=group_id,
        starts_at=at, origin=origin, opened_by=actor, start_reason=reason)


def close_group_period(actor, student, enrollment, *, at, reason):
    period = StudentGroupPeriod.objects.select_for_update().filter(student=student, ends_at__isnull=True).first()
    if period is None and student.current_group_id is None:
        return
    if period is None or period.enrollment_id != enrollment.pk or period.group_id != student.current_group_id or at < period.starts_at:
        raise GroupPeriodConflict("Revisa el período del grupo antes de continuar.")
    period.ends_at = at
    period.closed_by = actor
    period.end_reason = reason
    period.save(update_fields=["ends_at", "closed_by", "end_reason"])


def transfer_group(actor, student, enrollment, group, *, at, reason):
    close_group_period(actor, student, enrollment, at=at, reason=reason)
    open_group_period(actor, student, enrollment, group_id=group.pk, at=at, reason=reason,
                      origin=StudentGroupPeriod.Origin.TRANSFER)


def membership_at(student_id, at):
    # A historical lookup, not an attendance eligibility or authorization rule.
    return StudentGroupPeriod.objects.filter(student_id=student_id, starts_at__lte=at).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=at)).first()
