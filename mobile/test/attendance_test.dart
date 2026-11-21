import 'dart:convert';

import 'package:club_ayuwn/attendance_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _session = '00000000-0000-4000-8000-000000000001';
const _record = '00000000-0000-4000-8000-000000000002';
http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> _row(
  int student, {
  bool confirmed = false,
  String status = 'absent',
  bool canCorrect = true,
}) => {
  'id': confirmed
      ? (student == 1 ? _record : '00000000-0000-4000-8000-000000000003')
      : null,
  'student_id': student,
  'display_name': student == 1 ? 'Emilia Rojas Solís' : 'Sofía Pérez Muñoz',
  'status': confirmed ? status : null,
  'revision': confirmed ? 0 : null,
  'can_correct': confirmed && canCorrect,
  'author_name': 'Natalia Ferrada Rivas',
  'updated_by_name': 'Natalia Ferrada Rivas',
  'updated_at_display': '21/11/2026 17:20:00',
};
Object _roster({
  bool confirmed = false,
  bool teacher = true,
  bool guardian = false,
  String first = 'absent',
  bool corrected = false,
}) => {
  'session': {
    'id': _session,
    'revision': confirmed ? 1 : 0,
    'group_name': 'Grupo Mañana',
    'starts_at_display': '21/11/2026 17:00:00',
  },
  'records': [
    {
      ..._row(1, confirmed: confirmed, status: first, canCorrect: teacher),
      if (corrected) 'updated_by_name': 'Paula Vergara Ríos',
      if (corrected) 'revision': 1,
    },
    if (!guardian) _row(2, confirmed: confirmed, canCorrect: teacher),
  ],
  'can_confirm': teacher && !confirmed,
  'confirmed': confirmed,
  'message': confirmed
      ? 'Asistencia confirmada.'
      : 'Sin confirmar: una marca pendiente no significa ausencia.',
  'roster_token': teacher ? '${'a' * 64}' : null,
  'entry_deadline_display': '21/11/2026 20:00:00',
};
Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<List<bool?>> _open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final results = <bool?>[];
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            child: const Text('Abrir asistencia'),
            onPressed: () async {
              results.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => AttendancePage(
                      accessToken: 'synthetic-attendance-token',
                      sessionId: _session,
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-attendance-token',
                        );
                        return handler(request);
                      }),
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ),
    ),
  );
  await _tap(tester, find.text('Abrir asistencia'));
  return results;
}

Future<void> _mark(WidgetTester tester, int student, String value) async {
  await _tap(
    tester,
    find.descendant(
      of: find.byKey(ValueKey('attendance-mark-$student')),
      matching: find.text(value),
    ),
  );
}

void main() {
  testWidgets(
    'No convierte omisiones en ausencias ni confirma una lista incompleta',
    (tester) async {
      var writes = 0;
      await _open(tester, (request) async {
        if (request.method == 'POST') writes++;
        return _json(_roster());
      });
      await _tap(tester, find.byKey(const ValueKey('attendance-confirm')));
      expect(writes, 0);
      expect(
        find.text(
          'Marca presente o ausente para todas las alumnas antes de confirmar.',
        ),
        findsOneWidget,
      );
      await _mark(tester, 1, 'Presente');
      await _tap(tester, find.byKey(const ValueKey('attendance-confirm')));
      expect(writes, 0);
      expect(find.text('Sin marcar: 1'), findsOneWidget);
    },
  );

  testWidgets(
    'Reintenta la misma confirmación tras perder la respuesta sin cambiar marcas o UUID',
    (tester) async {
      final writes = <Map<String, dynamic>>[];
      var confirmed = false;
      await _open(tester, (request) async {
        if (request.method == 'GET')
          return _json(_roster(confirmed: confirmed, first: 'present'));
        writes.add(jsonDecode(request.body) as Map<String, dynamic>);
        confirmed = true;
        if (writes.length == 1)
          throw http.ClientException('synthetic lost reply');
        return _json(_roster(confirmed: true, first: 'present'));
      });
      await _mark(tester, 1, 'Presente');
      await _mark(tester, 2, 'Ausente');
      await _tap(tester, find.byKey(const ValueKey('attendance-confirm')));
      expect(find.text('Reintentar confirmación'), findsOneWidget);
      await _tap(tester, find.byKey(const ValueKey('attendance-confirm')));
      expect(writes, hasLength(2));
      expect(writes.last, writes.first);
      expect(writes.first['records'], [
        {'student_id': 1, 'status': 'present'},
        {'student_id': 2, 'status': 'absent'},
      ]);
      expect(find.byKey(const ValueKey('attendance-confirm')), findsNothing);
      expect(find.text('Asistencia confirmada.'), findsOneWidget);
    },
  );

  testWidgets(
    'Docente distinta corrige con motivo y conserva la autora inicial visible',
    (tester) async {
      var changed = false;
      var posts = 0;
      await _open(tester, (request) async {
        if (request.method == 'GET')
          return _json(
            _roster(
              confirmed: true,
              first: changed ? 'present' : 'absent',
              corrected: changed,
            ),
          );
        expect(request.url.path, '/api/asistencias/$_record/corregir/');
        posts++;
        expect(jsonDecode(request.body)['reason'], 'Corrección revisada');
        changed = true;
        return _json({
          ..._row(1, confirmed: true, status: 'present'),
          'revision': 1,
        });
      });
      await _tap(
        tester,
        find.byKey(const ValueKey('attendance-correct-$_record')),
      );
      await _tap(
        tester,
        find.descendant(
          of: find.byKey(const ValueKey('attendance-correction-status')),
          matching: find.text('Presente'),
        ),
      );
      await _tap(
        tester,
        find.byKey(const ValueKey('attendance-correction-confirm')),
      );
      expect(posts, 0);
      expect(find.text('Indica el motivo de la corrección.'), findsOneWidget);
      await tester.enterText(
        find.byKey(const ValueKey('attendance-correction-reason')),
        'Corrección revisada',
      );
      await _tap(
        tester,
        find.byKey(const ValueKey('attendance-correction-confirm')),
      );
      expect(posts, 1);
      expect(
        find.text('Registro inicial: Natalia Ferrada Rivas'),
        findsWidgets,
      );
      expect(
        find.textContaining('Última actualización: Paula Vergara Ríos'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'Un conflicto de revisión exige recargar y no muestra éxito de corrección',
    (tester) async {
      await _open(
        tester,
        (request) async => request.method == 'GET'
            ? _json(_roster(confirmed: true))
            : _json({'detail': 'Otra docente actualizó esta marca.'}, 409),
      );
      await _tap(
        tester,
        find.byKey(const ValueKey('attendance-correct-$_record')),
      );
      await _tap(
        tester,
        find.descendant(
          of: find.byKey(const ValueKey('attendance-correction-status')),
          matching: find.text('Presente'),
        ),
      );
      await tester.enterText(
        find.byKey(const ValueKey('attendance-correction-reason')),
        'Revisión',
      );
      await _tap(
        tester,
        find.byKey(const ValueKey('attendance-correction-confirm')),
      );
      expect(find.text('Otra docente actualizó esta marca.'), findsOneWidget);
      expect(find.text('Actualizar lista'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('attendance-correction-confirm')),
        findsNothing,
      );
    },
  );

  testWidgets(
    'Apoderada ve solo su alumna y su historial sin controles de escritura',
    (tester) async {
      await _open(tester, (request) async {
        if (request.url.path.endsWith('/historial/'))
          return _json({
            'count': 1,
            'next': null,
            'results': [
              {
                'before_status': 'absent',
                'after_status': 'present',
                'actor_name': 'Paula Vergara Ríos',
                'reason': null,
                'created_at_display': '21/11/2026 17:30:00',
                'effective_at_display': '21/11/2026 17:30:00',
              },
            ],
          });
        return _json(
          _roster(
            confirmed: true,
            teacher: false,
            guardian: true,
            first: 'present',
          ),
        );
      });
      expect(find.text('Sofía Pérez Muñoz'), findsNothing);
      expect(find.text('Corregir'), findsNothing);
      expect(find.byKey(const ValueKey('attendance-confirm')), findsNothing);
      await _tap(
        tester,
        find.byKey(const ValueKey('attendance-history-$_record')),
      );
      expect(find.text('Ausente → Presente'), findsOneWidget);
      expect(find.textContaining('Paula Vergara Ríos'), findsOneWidget);
    },
  );

  testWidgets('Súper Admin consulta lista completa sin confirmar ni corregir', (
    tester,
  ) async {
    await _open(
      tester,
      (_) async => _json(_roster(confirmed: true, teacher: false)),
    );
    expect(find.text('Emilia Rojas Solís'), findsOneWidget);
    expect(find.text('Sofía Pérez Muñoz'), findsOneWidget);
    expect(find.text('Corregir'), findsNothing);
    expect(find.byKey(const ValueKey('attendance-confirm')), findsNothing);
  });

  for (final status in [403, 503]) {
    testWidgets(
      'Recarga $status retira los datos sin convertirlos en lista vacía',
      (tester) async {
        var calls = 0;
        await _open(
          tester,
          (_) async => ++calls == 1 ? _json(_roster()) : _json({}, status),
        );
        await _tap(tester, find.text('Actualizar'));
        expect(find.text('Emilia Rojas Solís'), findsNothing);
        expect(
          find.text('No hay registros de asistencia visibles.'),
          findsNothing,
        );
        expect(find.byKey(const ValueKey('attendance-confirm')), findsNothing);
      },
    );
  }

  testWidgets('Sesión vencida devuelve la señal de expiración', (tester) async {
    final result = await _open(tester, (_) async => _json({}, 401));
    expect(result, [true]);
  });
}
