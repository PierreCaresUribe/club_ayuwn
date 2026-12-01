"""Clean, reproducible fixtures for an independent academic installation.

Never imports cloud records, payment receipts or private credentials. Activity
dates are relative to installation; insertion and audit timestamps stay real.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import secrets
from uuid import NAMESPACE_URL, uuid5

from django.contrib.auth.password_validation import validate_password
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from accounts.activation_service import activate_account, issue_activation_code, ActivationStatus
from accounts.models import User, AccountRegistration, RoleChange
from accounts.registration_views import create_named_account
from config.time_display import club_timezone
from demo_population import PEOPLE, STUDENTS
from .demo_history import FAMILIES
from .attendance import roster_state
from .evaluations import create_evaluation
from .guardianship_views import record_guardianship_creation
from .models import (Student, Enrollment, EnrollmentChange, StudentGroupPeriod,
    Guardianship, TeachingAssignment, TeachingAssignmentChange, TrainingGroup,
    StudentRegistration, AttendanceSubmission, AttendanceRecord, AttendanceChange,
    StudentAccount)
from .student_accounts import create_student_account
from .student_categories import record_initial_category
from .tariffs import configure_tariff
from .monthly_charges import preview_charge, issue_charge
from .training_sessions import create_session

DATASET = 'club-ayuwn-university-v1'
REASON = 'Inicialización ficticia de la entrega académica local; no representa actividad real del club.'


def key(kind, value):
    return uuid5(NAMESPACE_URL, f'{DATASET}/{kind}/{value}')


@transaction.atomic
def create_content(passwords):
    marker = AccountRegistration.objects.select_related('target').filter(request_id=key('installation', 'complete')).first()
    if marker:
        if marker.payload.get('dataset') != DATASET:
            raise ValueError('El marcador local no corresponde a esta entrega.')
        return False
    if User.objects.exists() or Student.objects.exists():
        raise ValueError('La carga local requiere una base vacía; no reemplazará datos existentes.')
    now = timezone.now()
    today = timezone.localdate(now, club_timezone())
    start = datetime.combine(today.replace(day=1)-timedelta(days=30), time(0), tzinfo=club_timezone())
    admin = User.objects.create_user(username='admin_demo', password=passwords['admin'],
        role='super_admin', first_name='Administración', last_name='Local', is_staff=True, is_superuser=False)
    validate_password(passwords['admin'], user=admin)
    RoleChange.objects.create(actor=admin, target=admin, previous_role='', new_role='super_admin')
    groups = {code: TrainingGroup.objects.create(name=name)
        for code, name in [('morning', 'Grupo Mañana'), ('afternoon', 'Grupo Tarde')]}
    people = {}
    extra = [(k, first, last, 'guardian', '') for k, first, last, _, _ in FAMILIES]
    for index, (identity, first, last, role, _) in enumerate((*PEOPLE, *extra)):
        password = (passwords['teacher'] if identity == 'natalia' else
                    passwords['guardian'] if identity == 'valentina' else secrets.token_urlsafe(28))
        person = create_named_account({'first_name': first, 'last_name': last, 'role': role,
            'contact_phone': f'+569000002{index:02}', 'contact_revision': 1}, password)
        validate_password(password, user=person)
        people[identity] = person
        RoleChange.objects.create(actor=admin, target=person, previous_role='', new_role=role)
        AccountRegistration.objects.create(actor=admin, target=person, request_id=key('account', identity),
            payload={'dataset': DATASET, 'role': role, 'username': person.username, 'reason': REASON})
    teachers = {'morning': people['natalia'], 'afternoon': people['fernanda']}
    for group, teacher in teachers.items():
        assignment = TeachingAssignment.objects.create(teacher=teacher, group=groups[group], starts_at=start)
        TeachingAssignmentChange.objects.create(actor=admin, assignment=assignment, action='created')
    pupils = list(STUDENTS)
    pupils.append(('lucia', 'Lucia Valdés Torres', 'valentina', 'morning'))
    for family, _, _, _, children in FAMILIES:
        pupils.extend((child, name, family, 'morning' if group == 1 else 'afternoon')
            for child, name, _, _, group in children)
    categories = ('INICIO', 'INTERMEDIO', 'PREPARACION', 'FEDERADA')
    created_students = []
    for index, (identity, name, guardian, group) in enumerate(pupils):
        student = Student.objects.create(display_name=name, current_group=groups[group],
            birth_date=date(2011+index%7, 1+index%12, 5+index%20), category=categories[index%4])
        created_students.append(student)
        link = Guardianship.objects.create(student=student, guardian=people[guardian], kind='primary',
            can_view=True, can_pay=guardian == 'camila', can_justify_absence=guardian == 'camila', starts_at=start)
        record_guardianship_creation(admin, link)
        enrollment = Enrollment.objects.create(student=student, starts_at=start)
        EnrollmentChange.objects.create(enrollment=enrollment, actor=admin, after_status='habilitada',
            effective_at=start, reason=REASON, origin='registration')
        StudentGroupPeriod.objects.create(student=student, enrollment=enrollment, group=groups[group],
            starts_at=start, origin='registration', opened_by=admin, start_reason=REASON)
        record_initial_category(admin, student, {'demo_dataset': DATASET})
        StudentRegistration.objects.create(actor=admin, student=student, request_id=key('pupil', identity),
            payload={'display_name': name, 'group_id': groups[group].pk,
                'guardian_id': people[guardian].pk, 'category': student.category})
        create_student_account(actor_id=admin.pk, student_id=student.pk, request_id=key('pupil', identity))
    for group_code, group in groups.items():
        teacher = teachers[group_code]
        for offset in (-12, -9, -5, -2, 2, 5, 7):
            day = today+timedelta(days=offset)
            at = datetime.combine(day, time(10 if group_code == 'morning' else 16), tzinfo=club_timezone())
            session, _ = create_session(admin, {'request_id': key('class', f'{group_code}/{offset}'),
                'group_id': group.pk, 'starts_at': at, 'ends_at': at+timedelta(minutes=90)})
            if offset > 0:
                continue
            periods, digest = roster_state(session)
            submission = AttendanceSubmission.objects.create(session=session, author=teacher,
                confirmed_at=now, roster_digest=digest)
            for period in periods:
                status = 'absent' if (period.student_id+abs(offset))%11 == 0 else 'present'
                record = AttendanceRecord.objects.create(submission=submission, student=period.student,
                    enrollment=period.enrollment, group_period=period, status=status, updated_by=teacher, updated_at=now)
                AttendanceChange.objects.create(record=record, actor=teacher, after_status=status,
                    action='confirmed', reason=REASON, effective_at=now)
                if offset in (-9, -5, -2) and status == 'present':
                    create_evaluation(teacher, period.student_id, {'request_id': key('grade', f'{period.student_id}/{offset}'),
                        'student_revision': 0, 'evaluation_date': day,
                        'criterion': f'Control técnico · Demo local {abs(offset)}',
                        'grade': Decimal('5.0')+Decimal(period.student_id%10)/10})
            session.attendance_confirmed_at = now
            session.revision += 1
            session.save(update_fields=['attendance_confirmed_at', 'revision'])
        configure_tariff(admin, {'request_id': key('tariff', group_code), 'kind': 'group',
            'target_id': group.pk, 'month': today.replace(day=1), 'revision': 0,
            'amount': 30000 if group_code == 'morning' else 35000, 'reason': REASON})
    martina = next(s for s in created_students if s.display_name == 'Martina Rojas Solís')
    preview = preview_charge(admin, martina.pk, today.replace(day=1), 5)
    issue_charge(admin, martina.pk, {'request_id': key('monthly', 'martina'), 'preview_token': preview['preview_token']})
    AccountRegistration.objects.create(actor=admin, target=admin, request_id=key('installation', 'complete'),
        payload={'dataset': DATASET, 'reason': REASON})
    return True


def initialize_content(passwords):
    if not getattr(settings, 'LOCAL_DEMO', False):
        raise ImproperlyConfigured('Los datos de la entrega solo pueden cargarse en el perfil de demostración local.')
    created = create_content(passwords)
    # Activation intentionally happens outside the fixture transaction: the
    # ordinary service enforces a durable commit and password validation.
    pupil = StudentAccount.objects.select_related('user').get(student__display_name='Lucia Valdés Torres').user
    if not pupil.is_active:
        admin = User.objects.get(username='admin_demo')
        activation = issue_activation_code(actor_id=admin.pk, user_id=pupil.pk)
        result = activate_account(username=pupil.username, code=activation.code, new_password=passwords['student'])
        if result.status != ActivationStatus.ACTIVATED:
            raise ValueError('La activación local no superó la validación de contraseña.')
    return {'dataset': DATASET, 'created': created, 'students': Student.objects.count(),
        'guardians': User.objects.filter(role='guardian').count(),
        'teachers': User.objects.filter(role='teacher').count(), 'payments_created': False}
