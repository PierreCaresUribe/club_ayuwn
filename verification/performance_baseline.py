"""Small, reproducible local processing baseline, never a hosted load test."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from math import ceil
from statistics import median
from threading import Barrier
from time import perf_counter
from uuid import uuid4


def measure(probe):
    from django.conf import settings
    from django.db import close_old_connections, connection, connections
    from django.test import override_settings
    from django.utils import timezone
    from rest_framework.test import APIClient
    from accounts.models import AuthSession, User, UserRole
    from accounts.tokens import issue_access_token
    from club.models import (Enrollment, Guardianship, Notice, Student, StudentAccount,
                             StudentGroupPeriod, TeachingAssignment, TrainingGroup)
    assert connection.settings_dict['NAME'].startswith('test_club_activation_')
    assert connection.settings_dict['HOST']=='127.0.0.1'
    assert int(connection.settings_dict['PORT'])!=5432
    assert int(connection.settings_dict['PORT'])==int(probe['test_database']['PORT'])
    base=timezone.now()-timedelta(days=1)
    root=User.objects.create(username='baseline.admin',role=UserRole.SUPER_ADMIN)
    teacher=User.objects.create(username='baseline.docente',role=UserRole.TEACHER)
    guardians=User.objects.bulk_create([User(username=f'baseline.apoderado.{i:02}',role=UserRole.GUARDIAN) for i in range(50)])
    pupil=User.objects.create(username='baseline.alumna',role=UserRole.STUDENT)
    groups=TrainingGroup.objects.bulk_create([TrainingGroup(name='Grupo ficticio A'),TrainingGroup(name='Grupo ficticio B')])
    students=Student.objects.bulk_create([Student(display_name=f'Alumna ficticia {i:03}',
        current_group=groups[i%2],birth_date=date(2015,1,1),category='INICIO') for i in range(200)])
    enrollments=Enrollment.objects.bulk_create([Enrollment(student=s,starts_at=base) for s in students])
    StudentGroupPeriod.objects.bulk_create([StudentGroupPeriod(student=s,enrollment=e,group=s.current_group,
        starts_at=base,opened_by=root,origin='registration',start_reason='Datos sintéticos de rendimiento')
        for s,e in zip(students,enrollments)])
    Guardianship.objects.bulk_create([Guardianship(student=s,guardian=guardians[i//4],kind='primary',
        can_view=True,can_pay=True,starts_at=base) for i,s in enumerate(students)])
    TeachingAssignment.objects.create(teacher=teacher,group=groups[0],starts_at=base)
    StudentAccount.objects.create(student=students[0],user=pupil,created_by=root)
    Notice.objects.bulk_create([Notice(author=root,request_id=uuid4(),scope='general' if i<100 else 'group',
        group=None if i<100 else groups[i%2],title=f'Aviso ficticio {i:03}',body='Contenido sintético') for i in range(200)])
    roles={'super_admin':(root,'/api/alumnas/?page=1',200),'teacher':(teacher,'/api/alumnas/?page=1',100),
           'guardian':(guardians[0],'/api/alumnas/?page=1',4),
           'student':(pupil,'/api/alumna/mi-informacion/?section=notices',150)}
    tokens={role:issue_access_token(AuthSession.objects.create(user=data[0],
        expires_at=timezone.now()+timedelta(minutes=30))) for role,data in roles.items()}

    def client_for(role):
        client=APIClient();client.credentials(HTTP_AUTHORIZATION='Bearer '+tokens[role]);return client

    def request(client,role):
        started=perf_counter();response=client.get(roles[role][1]);elapsed=perf_counter()-started
        assert response.status_code==200,(role,response.status_code)
        assert response.data['count']==roles[role][2],(role,response.data['count'])
        assert len(response.data['results'])<=20
        assert response['Cache-Control']=='no-store'
        return role,elapsed*1000

    sequential=[]
    with override_settings(AXES_ENABLED=False,DEBUG=False):
        for role in roles:
            client=client_for(role)
            request(client,role)  # One warm-up per endpoint, excluded below.
            sequential.extend(request(client,role) for _ in range(10))
        barrier=Barrier(8)

        def worker(index):
            close_old_connections()
            try:
                role=tuple(roles)[index%4];client=client_for(role);barrier.wait(timeout=15)
                return [request(client,role) for _ in range(10)]
            finally:
                connections['default'].close()

        started=perf_counter()
        with ThreadPoolExecutor(max_workers=8) as pool:
            concurrent=[row for batch in pool.map(worker,range(8)) for row in batch]
        concurrent_seconds=perf_counter()-started

    def summarize(rows):
        groups=defaultdict(list)
        for role,ms in rows:groups[role].append(ms)
        def stats(values):
            values=sorted(values)
            return {'requests':len(values),'median_ms':round(median(values),2),
                    'p95_nearest_rank_ms':round(values[ceil(.95*len(values))-1],2),'max_ms':round(max(values),2)}
        return {'total':stats([ms for _,ms in rows]),'by_role':{role:stats(values) for role,values in groups.items()}}

    return {'baseline_environment':'local disposable PostgreSQL, in-process Django APIClient, DEBUG=False',
        'synthetic_students':200,'synthetic_guardians':50,'synthetic_notices':200,
        'sequential':summarize(sequential),'concurrent':summarize(concurrent),
        'concurrent_workers':8,'concurrent_wall_seconds':round(concurrent_seconds,3),
        'concurrent_requests_per_second':round(len(concurrent)/concurrent_seconds,2),
        'measured_responses':120,'warmups_excluded':4,'all_responses_validated':True,
        'limits':['No HTTP/TLS, Flutter rendering, mobile network or hosted Render/Neon measured.',
                  'Short local baseline; no sustained load, maximum capacity, SLA or club KPI established.',
                  'Flow and FCM are not called; no payment or notification load test.',
                  'Dataset size is a test scenario, not an estimate of the actual club population.']}
