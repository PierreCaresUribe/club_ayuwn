"""Explicit, default-deny API surface for the read-only pupil account."""
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

STUDENT_READ_PATH = '/api/alumna/mi-informacion/'


def student_is_enrolled(user_id):
    from club.models import StudentAccount
    return StudentAccount.objects.filter(user_id=user_id,
        student__enrollments__starts_at__lte=timezone.now(),
        student__enrollments__ends_at__isnull=True,
        student__enrollments__status__in=['habilitada', 'suspendida']).exists()


def enforce_student_scope(request, user):
    # Public activation/recovery are independent; here the JWT/session is valid.
    if user.role != 'student':
        return
    allowed = ((request.path == STUDENT_READ_PATH and request.method in ('GET', 'HEAD', 'OPTIONS'))
               or (request.path == '/api/auth/logout/' and request.method == 'POST'))
    if not allowed:
        raise PermissionDenied('Esta cuenta solo puede consultar su propia información deportiva.')
