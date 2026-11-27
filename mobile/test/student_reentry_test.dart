import 'dart:convert';

import 'package:club_ayuwn/student_reentry_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _old = '00000000-0000-4000-8000-000000000001';
const _new = '00000000-0000-4000-8000-000000000002';
Object _options() => {
  'student_name': 'Emilia Rojas Solís',
  'revision': 1,
  'previous_enrollment_id': _old,
  'today': '2026-11-20',
  'profile': {
    'birth_date': '2014-06-10',
    'contact_phone': '+56900000000',
    'address': '',
    'run': null,
  },
  'groups': [
    {'id': 1, 'name': 'Grupo Mañana'},
  ],
  'guardians': [
    {'id': 7, 'name': 'Camila Solís Leiva'},
  ],
  'teachers': [
    {
      'id': 9,
      'name': 'Natalia Ferrada Rivas',
      'group_ids': [1],
    },
  ],
  'categories': [
    {'code': 'INICIO', 'name': 'Inicio'},
    {'code': 'INTERMEDIO', 'name': 'Intermedio'},
    {'code': 'PREPARACION', 'name': 'Preparación'},
    {'code': 'FEDERADA', 'name': 'Federada'},
  ],
};
http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Object _success() => {
  'id': 1,
  'enrollment_id': _new,
  'status': 'habilitada',
  'revision': 2,
};

Future<List<String?>> _open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final results = <String?>[];
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: Builder(
        builder: (context) => Scaffold(
          body: FilledButton(
            child: const Text('Abrir ficha'),
            onPressed: () async {
              final result = await Navigator.push<String>(
                context,
                MaterialPageRoute(
                  builder: (_) => StudentReentryPage(
                    accessToken: 'synthetic-reentry-token',
                    studentId: 1,
                    clientFactory: () => MockClient((request) async {
                      expect(request.followRedirects, isFalse);
                      expect(
                        request.headers['Authorization'],
                        'Bearer synthetic-reentry-token',
                      );
                      expect(request.url.path, '/api/alumnas/1/reingreso/');
                      return handler(request);
                    }),
                  ),
                ),
              );
              results.add(result);
            },
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('Abrir ficha'));
  await tester.pumpAndSettle();
  return results;
}

Future<void> _tap(WidgetTester tester, String key) async {
  final finder = find.byKey(ValueKey(key));
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _pick(WidgetTester tester, String key, String value) async {
  await _tap(tester, key);
  await tester.tap(find.text(value).last);
  await tester.pumpAndSettle();
}

Future<void> _fill(WidgetTester tester) async {
  final guardian = find.descendant(
    of: find.byKey(const ValueKey('reentry-guardian')),
    matching: find.byType(TextField),
  );
  await tester.ensureVisible(guardian);
  await tester.tap(guardian);
  await tester.pumpAndSettle();
  await tester.tap(find.text('Camila Solís Leiva').last);
  await tester.pumpAndSettle();
  await _pick(tester, 'reentry-group', 'Grupo Mañana');
  await _pick(tester, 'reentry-category', 'Intermedio');
  await _pick(tester, 'reentry-teacher-1', 'Natalia Ferrada Rivas');
  await _tap(tester, 'reentry-date');
  await tester.tap(find.text('OK'));
  await tester.pumpAndSettle();
  final reason = find.byKey(const ValueKey('reentry-reason'));
  await tester.ensureVisible(reason);
  await tester.enterText(reason, 'Reincorporación al club');
}

void main() {
  testWidgets(
    'Reingreso requiere datos revisados y confirmación docente externa explícita',
    (tester) async {
      var writes = 0;
      final results = await _open(tester, (request) async {
        if (request.method == 'GET') return _json(_options());
        writes++;
        final data = jsonDecode(request.body) as Map;
        expect(data['guardian_id'], 7);
        expect(data, isNot(contains('contact_phone')));
        expect(data['group_id'], 1);
        expect(data['category'], 'INTERMEDIO');
        expect(data['confirmed_by_id'], 9);
        expect(data['confirmation_date'], '2026-11-20');
        expect(data['confirmation_received'], true);
        expect(data['previous_enrollment_id'], _old);
        expect(data.containsKey('recorded_at'), isFalse);
        expect(data.containsKey('recorded_by_id'), isFalse);
        return _json(_success());
      });
      await _fill(tester);
      await _tap(tester, 'confirm-reentry');
      expect(writes, 0);
      await _tap(tester, 'reentry-confirmed');
      await _pick(tester, 'reentry-category', 'Federada');
      expect(
        tester
            .widget<CheckboxListTile>(
              find.byKey(const ValueKey('reentry-confirmed')),
            )
            .value,
        isFalse,
      );
      await _pick(tester, 'reentry-category', 'Intermedio');
      await _tap(tester, 'reentry-confirmed');
      await _tap(tester, 'confirm-reentry');
      expect(writes, 1);
      expect(results, ['reenrolled']);
    },
  );

  testWidgets('No se completa el reingreso con selecciones vacías', (
    tester,
  ) async {
    var writes = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') writes++;
      return _json(_options());
    });
    await _tap(tester, 'confirm-reentry');
    expect(writes, 0);
    expect(find.text('Selecciona un grupo.'), findsOneWidget);
  });

  testWidgets(
    'Un reintento incierto conserva solicitud y confirmación declarada',
    (tester) async {
      final payloads = <String>[];
      final results = await _open(tester, (request) async {
        if (request.method == 'GET') return _json(_options());
        payloads.add(request.body);
        if (payloads.length == 1)
          throw http.ClientException('Conexión interrumpida');
        return _json(_success());
      });
      await _fill(tester);
      await _tap(tester, 'reentry-confirmed');
      await _tap(tester, 'confirm-reentry');
      expect(results, isEmpty);
      expect(find.text('Reintentar el mismo reingreso'), findsOneWidget);
      await _tap(tester, 'confirm-reentry');
      expect(payloads.length, 2);
      expect(payloads[1], payloads[0]);
      expect(results, ['reenrolled']);
    },
  );

  testWidgets('Conflicto del servidor no anuncia reingreso exitoso', (
    tester,
  ) async {
    final results = await _open(
      tester,
      (request) async => request.method == 'GET'
          ? _json(_options())
          : _json({
              'detail': 'La ficha cambió. Recarga antes de continuar.',
            }, 409),
    );
    await _fill(tester);
    await _tap(tester, 'reentry-confirmed');
    await _tap(tester, 'confirm-reentry');
    expect(results, isEmpty);
    expect(
      find.text('La ficha cambió. Recarga antes de continuar.'),
      findsOneWidget,
    );
    expect(find.text('Recargar datos'), findsOneWidget);
  });

  testWidgets('Sesión vencida devuelve expiración sin mostrar datos', (
    tester,
  ) async {
    final results = await _open(
      tester,
      (_) async => _json({'detail': 'Sesión vencida'}, 401),
    );
    expect(results, ['expired']);
    expect(find.text('Emilia Rojas Solís'), findsNothing);
  });

  testWidgets('Volver sin guardar no registra el reingreso', (tester) async {
    var writes = 0;
    final results = await _open(tester, (request) async {
      if (request.method == 'POST') writes++;
      return _json(_options());
    });
    await tester.tap(find.byTooltip('Back'));
    await tester.pumpAndSettle();
    expect(writes, 0);
    expect(results, [null]);
  });
}
