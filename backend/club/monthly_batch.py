"""Shared idempotent ordinary issuance. Never creates extraordinary charges."""
from uuid import UUID, uuid5

from rest_framework.exceptions import APIException

from .models import Student
from .monthly_charges import issue_charge, preview_charge


def emit_batch(actor, month, due_day, *, apply=False, origin='command'):
    result = dict(mode='apply' if apply else 'simulation', month=month.strftime('%Y-%m'),
                  issued=0, eligible=0, existing=0, review=0, failed=0)
    ids = Student.objects.filter(enrollments__status='habilitada').order_by('pk').values_list('pk', flat=True).distinct()
    for student_id in ids.iterator():
        try:
            preview = preview_charge(actor, student_id, month, due_day)
            if preview.get('existing') is not None:
                result['existing'] += 1
                continue
            if not preview['can_issue']:
                result['review'] += 1
                continue
            result['eligible'] += 1
            if apply:
                request_id = uuid5(UUID('b5aa6255-674d-44fd-bfb4-572607e56c25'),
                                   f'ordinary-v2:{student_id}:{month.isoformat()}')
                issue_charge(actor, student_id,
                             {'preview_token': preview['preview_token'], 'request_id': request_id},
                             origin=origin)
                result['issued'] += 1
        except APIException:
            result['failed'] += 1
    return result
