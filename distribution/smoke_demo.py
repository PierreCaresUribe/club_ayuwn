"""HTTP checks against the isolated Docker installation, never against Render."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import secrets
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

ENV_NAMES = ('DJANGO_SECRET_KEY', 'JWT_SIGNING_KEY', 'DB_OWNER_PASSWORD', 'DB_APP_PASSWORD',
    'DEMO_ADMIN_PASSWORD', 'DEMO_TEACHER_PASSWORD', 'DEMO_GUARDIAN_PASSWORD', 'DEMO_STUDENT_PASSWORD')


def new_environment(path):
    if path.exists():
        raise ValueError('Refusing to replace credentials of an existing installation')
    path.write_text('DEMO_WEB_PORT=8787\n' + ''.join(f'{name}={secrets.token_urlsafe(48)}\n'
        for name in ENV_NAMES), encoding='ascii')


def check(path, output, *, verify_persistence=False):
    values = dict(line.split('=', 1) for line in path.read_text(encoding='ascii').splitlines())
    port = int(values['DEMO_WEB_PORT'])
    origin = f'http://127.0.0.1:{port}'
    checks = []

    def call(method, route, token=None, data=None, expected=200):
        if not route.startswith('/') or route.startswith('//'):
            raise ValueError('Only local relative routes are accepted')
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer '+token
        request = Request(origin+route, method=method, headers=headers,
            data=None if data is None else json.dumps(data).encode())
        try:
            response = urlopen(request, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == expected, f'{method} {route}: HTTP {response.status}'
            body = response.read(8_000_001)
            assert len(body) <= 8_000_000
            content_type = response.headers.get('Content-Type', '')
        return json.loads(body) if 'application/json' in content_type else body

    for attempt in range(90):
        try:
            call('GET', '/healthz/')
            break
        except (OSError, AssertionError):
            if attempt == 89:
                raise
            time.sleep(2)
    assert b'<html' in call('GET', '/').lower()
    assert len(call('GET', '/main.dart.js')) > 1_000_000
    checks += ['health_http', 'compiled_web_served']
    tokens = {}
    identities = {'admin': ('admin_demo', 'super_admin'), 'teacher': ('natalia.ferrada', 'teacher'),
        'guardian': ('valentina.munoz', 'guardian'), 'student': ('lucia.valdes', 'student')}
    for kind, (username, role) in identities.items():
        response = call('POST', '/api/auth/login/', data={'username': username,
            'password': values[f'DEMO_{kind.upper()}_PASSWORD']})
        assert response['role'] == role
        tokens[kind] = response['access']
    checks.append('four_real_password_logins')
    listing = call('GET', '/api/alumnas/?page=1', tokens['admin'])
    assert listing['count'] == 15
    # The page size is deliberately independent from the fixture's total.
    rows = listing['results']
    page = 2
    while len(rows) < listing['count']:
        rows += call('GET', f'/api/alumnas/?page={page}', tokens['admin'])['results']
        page += 1
    lucia = next(row for row in rows if row['display_name'] == 'Lucia Valdés Torres')
    path_detail = f"/api/alumnas/{lucia['id']}/"
    for kind in ('admin', 'teacher', 'guardian'):
        call('GET', path_detail, tokens[kind])
    for kind in ('teacher', 'guardian', 'student'):
        call('GET', '/api/accounts/', tokens[kind], expected=403)
    call('GET', '/api/alumnas/', tokens['student'], expected=403)
    own = call('GET', '/api/alumna/mi-informacion/', tokens['student'])
    assert set(own['student']) == {'display_name', 'group_name', 'category_name'}
    checks += ['fifteen_pupils', 'four_role_read_boundaries', 'student_data_minimization']
    evaluations_path = f"/api/alumnas/{lucia['id']}/evaluaciones/"
    criterion = 'Comprobación HTTP de la instalación local'
    if not verify_persistence:
        detail = call('GET', path_detail, tokens['teacher'])
        call('POST', evaluations_path, tokens['teacher'], data={'request_id': str(uuid4()),
            'student_revision': detail['revision'],
            'evaluation_date': datetime.now(ZoneInfo('America/Santiago')).date().isoformat(),
            'criterion': criterion, 'grade': '6.0'}, expected=201)
    for kind in ('admin', 'teacher', 'guardian'):
        evaluations = call('GET', evaluations_path, tokens[kind])
        assert any(row['criterion'] == criterion and row['grade'] == '6.0' for row in evaluations['results'])
    own = call('GET', '/api/alumna/mi-informacion/?section=evaluations', tokens['student'])
    assert any(row['title'] == criterion and row['grade'] == '6.0' for row in own['results'])
    call('POST', evaluations_path, tokens['admin'], data={}, expected=403)
    call('POST', '/api/avisos/', tokens['student'], data={}, expected=403)
    checks += ['teacher_grade_reaches_guardian_and_pupil', 'admin_cannot_write_grades', 'pupil_cannot_publish']
    charges = call('GET', '/api/mensualidades/', tokens['admin'])
    assert charges['count'] == 1
    assert not charges['results'][0]['can_pay_online']
    checks.append('external_payment_disabled')
    if verify_persistence:
        checks.append('grade_and_accounts_survive_restart_without_reseeding')
    for token in tokens.values():
        call('POST', '/api/auth/logout/', token, expected=204)
        call('POST', '/api/auth/logout/', token, expected=401)
    checks.append('logout_revokes_session')
    output.write_text(json.dumps({'status': 'passed', 'target': 'isolated_local_docker',
        'checks': checks, 'checks_count': len(checks), 'external_payment_sent': False,
        'cloud_secrets_used': False, 'browser_interaction_tested': False}, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'status': 'passed', 'checks': len(checks), 'persistence': verify_persistence}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--env', type=Path, default=Path('distribution/.env'))
    parser.add_argument('--generate', action='store_true')
    parser.add_argument('--persistence', action='store_true')
    parser.add_argument('--output', type=Path, default=Path('distribution/docker-verification.json'))
    args = parser.parse_args()
    if args.generate:
        new_environment(args.env)
    else:
        check(args.env, args.output, verify_persistence=args.persistence)
