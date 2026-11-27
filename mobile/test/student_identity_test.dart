import 'dart:convert';

import 'package:club_ayuwn/student_registration_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Future<void> _tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> _enter(WidgetTester tester, String key, String text) async {
  final target = find.byKey(ValueKey(key));
  await tester.ensureVisible(target);
  if (key == 'student-birth-date') {
    tester.widget<TextFormField>(target).controller!.text = text;
  } else {
    await tester.enterText(target, text);
  }
  await tester.pump();
}

Future<void> _open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler, {
  bool complete = true,
}) async {
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: StudentRegistrationPage(
        accessToken: 'synthetic-profile-token',
        initialGroupId: 1,
        clientFactory: () => MockClient((request) async {
          expect(request.followRedirects, isFalse);
          expect(
            request.headers['Authorization'],
            'Bearer synthetic-profile-token',
          );
          if (request.method == 'GET' &&
              request.url.path == '/api/alumnas/registro/') {
            return _json({
              'today': '2026-11-20',
              'groups': [
                {'id': 1, 'name': 'Grupo Mañana'},
              ],
              'guardians': [
                {'id': 7, 'name': 'Camila Solís Leiva'},
              ],
              'categories': [
                {'code': 'INICIO', 'name': 'Inicio'},
              ],
            });
          }
          return handler(request);
        }),
      ),
    ),
  );
  await tester.pumpAndSettle();
  await tester.enterText(
    find.byType(TextFormField).first,
    'Emilia Rojas Solís',
  );
  if (complete) {
    await _enter(tester, 'student-birth-date', '2014-06-10');
  }
  await _tap(tester, find.byKey(const ValueKey('registration-category')));
  await _tap(tester, find.text('Inicio').last);
  final guardian = find.descendant(
    of: find.byKey(const ValueKey('registration-guardian')),
    matching: find.byType(TextField),
  );
  await _tap(tester, guardian);
  await _tap(tester, find.text('Camila Solís Leiva').last);
}

Finder get _save => find.widgetWithText(FilledButton, 'Registrar alumna');
Object _duplicate({bool canOverride = true}) => {
  'detail': 'Revisa una posible coincidencia.',
  'code': canOverride ? 'possible_duplicate' : 'run_exists',
  'can_override': canOverride,
  'candidates': [
    {'id': 1, 'display_name': 'Emilia Rojas Solís', 'birth_date': null},
  ],
};

void main() {
  testWidgets('Sin nacimiento no envía un alta incompleta', (tester) async {
    var writes = 0;
    await _open(tester, (_) async {
      writes++;
      return _json({}, 500);
    }, complete: false);
    await _tap(tester, _save);
    expect(writes, 0);
    expect(
      find.text('Selecciona la fecha de nacimiento con el calendario.'),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey('student-contact-phone')), findsNothing);
  });

  testWidgets('Muestra el rechazo del RUN sin anunciar un alta exitosa', (
    tester,
  ) async {
    var writes = 0;
    await _open(tester, (_) async {
      writes++;
      return _json({
        'run': ['El dígito verificador no es válido.'],
      }, 400);
    });
    await _enter(tester, 'student-run', '12.345.678-9');
    await _tap(tester, _save);
    expect(writes, 1);
    expect(find.text('El dígito verificador no es válido.'), findsOneWidget);
    expect(find.byType(StudentRegistrationPage), findsOneWidget);
  });

  testWidgets('Una coincidencia exige revisión antes de intentar otra ficha', (
    tester,
  ) async {
    final payloads = <Map<String, dynamic>>[];
    await _open(tester, (request) async {
      expect(jsonDecode(request.body), isNot(contains('contact_phone')));
      payloads.add(jsonDecode(request.body) as Map<String, dynamic>);
      return payloads.length == 1
          ? _json(_duplicate(), 409)
          : _json({'detail': 'Registro sintético detenido.'}, 400);
    });
    await _tap(tester, _save);
    expect(find.text('Revisa las fichas existentes'), findsOneWidget);
    expect(payloads, hasLength(1));
    await _tap(tester, _save);
    expect(payloads, hasLength(1));
    await _enter(
      tester,
      'duplicate-review-reason',
      'Identidad distinta revisada con administración',
    );
    await _tap(tester, _save);
    expect(payloads, hasLength(2));
    expect(
      payloads.last['duplicate_review_reason'],
      contains('Identidad distinta'),
    );
    expect(payloads.last['request_id'], payloads.first['request_id']);
  });

  testWidgets('Un RUN existente permite abrir su ficha y bloquea crear otra', (
    tester,
  ) async {
    var writes = 0;
    var reads = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') {
        writes++;
        return _json(_duplicate(canOverride: false), 409);
      }
      expect(request.method, 'GET');
      expect(request.url.path, '/api/alumnas/1/');
      reads++;
      return _json({
        'id': 1,
        'display_name': 'Emilia Rojas Solís',
        'revision': 1,
        'group_id': 1,
        'groups': [
          {'id': 1, 'name': 'Grupo Mañana'},
        ],
        'category': 'INICIO',
        'category_name': 'Inicio',
        'categories': [
          {'code': 'INICIO', 'name': 'Inicio'},
        ],
        'can_assign_initial_category': false,
        'today': '2026-11-20',
        'profile': {
          'birth_date': null,
          'contact_phone': '',
          'address': '',
          'run': null,
        },
        'current_enrollment': null,
        'last_enrollment': null,
        'is_withdrawn': true,
        'can_withdraw_enrollment': false,
      });
    });
    await _enter(tester, 'student-run', '12.345.678-5');
    await _tap(tester, _save);
    expect(tester.widget<FilledButton>(_save).onPressed, isNull);
    expect(find.byKey(const ValueKey('duplicate-review-reason')), findsNothing);
    await _tap(tester, find.widgetWithText(TextButton, 'Abrir ficha'));
    expect(reads, 1);
    expect(writes, 1);
    expect(find.byType(StudentRegistrationPage), findsNothing);
  });
}
