"""Explicit synthetic fixtures, never an API or a startup hook.

Historical fixtures keep created_at/updated_at at the real insertion time.
The privileged importer is NOT an exception to the ordinary attendance API's
two-hour deadline. It creates marked demonstration records, not proof that a
teacher used the application on the simulated dates. No notices or payments.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from django.db import connection, transaction
from django.contrib.auth.password_validation import validate_password
from django.db.models import Q
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from accounts.models import AccountRegistration, RoleChange, User
from accounts.registration_views import create_named_account, username_base
from config.time_display import club_timezone
from .attendance import roster_state
from .models import (AttendanceChange, AttendanceRecord, AttendanceSubmission,
    Evaluation, EvaluationChange, EvaluationCommand, Guardianship, Student,
    StudentRegistration, TeachingAssignment, TrainingGroup, TrainingSession,
    TrainingSessionChange, TrainingSessionCommand)
from .student_identity import command_digest
from .student_registration_views import StudentRegistrationView

DATASET = 'club-ayuwn-history-demo-20261129-v1'
REASON = 'Carga ficticia de demostración 20261129-v1; no corresponde a actividad real del club.'
ANCHOR = date(2026, 11, 29)
FAMILIES = (
    ('carolina', 'Carolina', 'Medina Arriagada', '+56900000101', (
        ('paz', 'Paz Castillo Medina', '2015-03-12', 'INICIO', 1),
        ('josefa', 'Josefa Castillo Medina', '2012-08-04', 'INTERMEDIO', 2),
    )),
    ('veronica', 'Verónica', 'Salazar Cuevas', '+56900000102', (
        ('agustina', 'Agustina Navarro Salazar', '2014-05-22', 'PREPARACION', 1),
        ('trinidad', 'Trinidad Navarro Salazar', '2017-02-10', 'INICIO', 2),
    )),
    ('lorena', 'Lorena', 'Vera Figueroa', '+56900000103', (
        ('renata', 'Renata Sanhueza Vera', '2013-09-15', 'INTERMEDIO', 2),
    )),
)
ORIGINAL_NAMES = (
    'Emilia Rojas Solís', 'Martina Rojas Solís', 'Antonia Rojas Solís',
    'Sofía Pérez Muñoz', 'Isidora Pérez Muñoz', 'Florencia Pérez Muñoz',
    'Julieta Fuentes Contreras', 'Amanda Fuentes Contreras', 'Catalina Fuentes Contreras',
)
GROUPS = {1: ('Grupo Mañana', 'natalia.ferrada', 10),
          2: ('Grupo Tarde', 'fernanda.lagos', 16)}
PAST_DAYS = (date(2026, 11, 22), date(2026, 11, 24), date(2026, 11, 26), date(2026, 11, 28))
FUTURE_DAYS = (date(2026, 11, 30), date(2026, 12, 2), date(2026, 12, 4))
CRITERIA = ('Equilibrio y postura', 'Coordinación y desplazamiento', 'Secuencia técnica')


class DemoHistoryError(RuntimeError):
    pass


def key(kind, identity):
    return uuid5(NAMESPACE_URL, f'{DATASET}/{kind}/{identity}')


def _post(view, actor, payload):
    request = APIRequestFactory().post('/api/fixture-operator/', payload, format='json')
    force_authenticate(request, user=actor)
    response = view.as_view()(request)
    if response.status_code not in (200, 201):
        raise DemoHistoryError(f'Validated fixture request failed with HTTP {response.status_code}')
    return response.data


def _valid_assignment(teacher, group, at):
    return TeachingAssignment.objects.filter(teacher=teacher, group=group,
        revoked_at__isnull=True, starts_at__lte=at).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gt=at)).exists()


def preflight():
    """No writes, credentials or personal contact values in the returned plan."""
    if timezone.localdate(timezone=club_timezone()) < ANCHOR:
        raise DemoHistoryError('The demonstration anchor is still in the future.')
    actor = User.objects.filter(username='admin_demo', role='super_admin', is_active=True).first()
    if actor is None:
        raise DemoHistoryError('The expected demonstration administrator is missing.')
    now = timezone.now()
    teachers = {}
    for group_id, (name, username, _) in GROUPS.items():
        if not TrainingGroup.objects.filter(pk=group_id, name=name).exists():
            raise DemoHistoryError('The expected demonstration groups changed.')
        teacher = User.objects.filter(username=username, role='teacher', is_active=True,
            is_staff=False, is_superuser=False).first()
        if teacher is None or not _valid_assignment(teacher, group_id, now):
            raise DemoHistoryError('The expected group teacher needs review.')
        teachers[group_id] = teacher
    if Student.objects.filter(display_name__in=ORIGINAL_NAMES).count() != len(ORIGINAL_NAMES):
        raise DemoHistoryError('Original fictional student identities changed or are duplicated.')
    now_links = Guardianship.objects.filter(kind='primary', starts_at__lte=now,
        revoked_at__isnull=True, guardian__role='guardian', guardian__is_active=True
        ).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
    if Student.objects.exclude(pk__in=now_links.values('student_id')).exists():
        raise DemoHistoryError('Resolve existing students without a primary guardian first.')
    if User.objects.filter(role='guardian', is_active=True).exclude(
            pk__in=now_links.values('guardian_id')).exists():
        raise DemoHistoryError('Resolve existing guardians without students first.')
    for family, first, last, _, pupils in FAMILIES:
        registered = AccountRegistration.objects.select_related('target').filter(
            actor=actor, request_id=key('guardian', family)).first()
        if registered:
            user = registered.target
            if (registered.payload.get('demo_dataset') != DATASET or
                    user.role != 'guardian' or user.is_staff or user.is_superuser or not user.is_active):
                raise DemoHistoryError('A fixture guardian changed; it will not be reset.')
        elif User.objects.filter(username__iexact=username_base(first, last)).exists():
            raise DemoHistoryError('An unrelated account collides with a proposed family.')
        for child, name, _, _, _ in pupils:
            previous = StudentRegistration.objects.filter(actor=actor, request_id=key('pupil', child)).first()
            if previous:
                if previous.student.display_name != name:
                    raise DemoHistoryError('A fixture student changed; it will not be overwritten.')
            elif Student.objects.filter(display_name__iexact=name).exists():
                raise DemoHistoryError('An unrelated student collides with a proposed family.')
    for group_id, (_, _, hour) in GROUPS.items():
        for day in (*PAST_DAYS, *FUTURE_DAYS):
            start = datetime.combine(day, time(hour), tzinfo=club_timezone())
            identity = key('class', f'{group_id}/{day}')
            if TrainingSession.objects.filter(group_id=group_id, starts_at__lt=start+timedelta(hours=1, minutes=30),
                    ends_at__gt=start).exclude(pk=identity).exists():
                raise DemoHistoryError('A proposed class overlaps existing activity; nothing was changed.')
            if not _valid_assignment(teachers[group_id], group_id, start):
                raise DemoHistoryError('A proposed class lacks a teacher assignment on its date.')
    return {'dataset': DATASET, 'fictional': True, 'new_guardians': 3, 'new_students': 5,
        'new_teachers': 0, 'new_groups': 0, 'historical_classes': 8, 'upcoming_classes': 6,
        'recording_dates': 'Actual server insertion time; no clock patching or audit backdating',
        'past_attendance_scope': 'Only original fictional pupils eligible at class start',
        'new_pupils_history': 'Enrollment starts now; no historical attendance before joining',
        'payments_or_notifications': False}


@transaction.atomic
def populate(*, confirmed_demo=False, guardian_passwords=None, fail_after_families=False):
    if confirmed_demo is not True:
        raise DemoHistoryError('Explicit synthetic demonstration operation required.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [792420180529])
    plan = preflight()
    actor = User.objects.select_for_update().get(username='admin_demo')
    changes = {'guardians': 0, 'students': 0, 'classes': 0, 'attendance': 0, 'evaluations': 0}
    passwords = guardian_passwords or {}
    for family, first, last, phone, pupils in FAMILIES:
        existing = AccountRegistration.objects.select_related('target').filter(
            actor=actor, request_id=key('guardian', family)).first()
        if existing:
            guardian = existing.target
        else:
            if family not in passwords:
                raise DemoHistoryError('New fictional guardian credentials must be privately prepared.')
            # Privileged fixture actors, not the ordinary end-user activation
            # flow (which deliberately requires a durable outer transaction).
            # Unique random credentials remain in the operator's private vault.
            guardian = create_named_account({'first_name': first, 'last_name': last,
                'role': 'guardian', 'contact_phone': phone, 'contact_revision': 1}, passwords[family])
            validate_password(passwords[family], user=guardian)
            RoleChange.objects.create(actor=actor, target=guardian, previous_role='', new_role='guardian')
            AccountRegistration.objects.create(actor=actor, target=guardian,
                request_id=key('guardian', family), payload={'first_name': first,
                    'last_name': last, 'role': 'guardian', 'username': guardian.username,
                    'demo_dataset': DATASET, 'reason': REASON})
            changes['guardians'] += 1
        for child, name, birth, category, group_id in pupils:
            if StudentRegistration.objects.filter(actor=actor, request_id=key('pupil', child)).exists():
                continue
            _post(StudentRegistrationView, actor, {
                'request_id': str(key('pupil', child)), 'identity_verified': True,
                'display_name': name, 'birth_date': birth, 'address_mode': 'none',
                'category': category, 'group_id': group_id, 'guardian_id': guardian.pk,
            })
            changes['students'] += 1
    if fail_after_families:
        raise DemoHistoryError('Synthetic rollback probe')
    now = timezone.now()
    original_ids = set(Student.objects.filter(display_name__in=ORIGINAL_NAMES).values_list('pk', flat=True))
    for group_id, (_, username, hour) in GROUPS.items():
        teacher = User.objects.get(username=username)
        for day in (*PAST_DAYS, *FUTURE_DAYS):
            identity = key('class', f'{group_id}/{day}')
            start = datetime.combine(day, time(hour), tzinfo=club_timezone())
            session = TrainingSession.objects.filter(pk=identity).first()
            if session:
                continue  # Existing fixtures and subsequent human edits are preserved.
            session = TrainingSession.objects.create(id=identity, group_id=group_id,
                starts_at=start, ends_at=start+timedelta(hours=1, minutes=30), created_by=actor)
            TrainingSessionChange.objects.create(session=session, actor=actor, action='created',
                effective_at=now, changes={'demo_dataset': DATASET, 'reason': REASON,
                    'group_id': group_id, 'starts_at': start.isoformat(), 'ends_at': session.ends_at.isoformat()})
            TrainingSessionCommand.objects.create(session=session, actor=actor,
                request_id=identity, action='created', payload_digest=command_digest({'demo_dataset': DATASET, 'id': str(identity)}))
            changes['classes'] += 1
            if day not in PAST_DAYS:
                continue
            periods, digest = roster_state(session)
            if not periods or any(p.student_id not in original_ids for p in periods):
                raise DemoHistoryError('Historical eligibility differs from the declared fixture scope.')
            submission = AttendanceSubmission.objects.create(session=session, author=teacher,
                confirmed_at=now, roster_digest=digest)
            for period in periods:
                status = 'absent' if (period.student_id + day.day) % 9 == 0 else 'present'
                record = AttendanceRecord.objects.create(submission=submission, student_id=period.student_id,
                    enrollment_id=period.enrollment_id, group_period=period, status=status,
                    updated_by=teacher, updated_at=now)
                AttendanceChange.objects.create(record=record, actor=teacher, after_status=status,
                    action='confirmed', reason=REASON, effective_at=now)
                changes['attendance'] += 1
                if day != PAST_DAYS[0] and status == 'present':
                    ordinal = PAST_DAYS.index(day)-1
                    eval_id = key('grade', f'{period.student_id}/{day}')
                    grade = Decimal('4.8') + Decimal((period.student_id * 3) % 12)/10 + Decimal(ordinal)/5
                    row = Evaluation.objects.create(id=eval_id, student_id=period.student_id,
                        enrollment_id=period.enrollment_id, group_id=group_id, author=teacher,
                        evaluation_date=day, criterion=CRITERIA[ordinal]+' · Demostración',
                        grade=grade, updated_at=now)
                    EvaluationChange.objects.create(evaluation=row, actor=teacher, after_grade=grade,
                        action='created', reason=REASON, effective_at=now)
                    EvaluationCommand.objects.create(evaluation=row, actor=teacher,
                        request_id=eval_id, action='created', payload_digest=command_digest({'demo_dataset': DATASET, 'id': str(eval_id)}))
                    changes['evaluations'] += 1
            session.attendance_confirmed_at = now
            session.revision += 1
            session.save(update_fields=['attendance_confirmed_at', 'revision'])
    # Recheck referential invariants inside the same all-or-nothing transaction.
    preflight()
    return {'dataset': DATASET, 'fictional': True, 'created': changes,
        'new_student_accounts': 'Pending activation with ordinary student-only scope',
        'server_timestamps_preserved': True, 'existing_rows_overwritten': False,
        'teacher_accounts_created': False, 'payments_or_notifications': False}
