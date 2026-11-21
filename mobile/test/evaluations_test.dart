import 'dart:convert';

import 'package:club_ayuwn/evaluations_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _id = '00000000-0000-4000-8000-000000000041';
http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> _row({
  bool teacher = true,
  String grade = '5.5',
  int revision = 0,
}) => {
  'id': _id,
  'student_id': 1,
  'group_name': 'Grupo Mañana',
  'evaluation_date': '2026-11-21',
  'evaluation_date_display': '21/11/2026',
  'criterion': 'Equilibrio en desplazamiento',
  'grade': grade,
  'revision': revision,
  'author_name': 'Natalia Ferrada Rivas',
  'created_at_display': '21/11/2026 15:00:00',
  'updated_at_display': '21/11/2026 15:05:00',
  'can_correct': teacher,
};
Map<String, dynamic> _list({
  bool teacher = true,
  List<Map<String, dynamic>>? rows,
}) => {
  'student': {'id': 1, 'display_name': 'Emilia Rojas Solís', 'revision': 3},
  'can_create': teacher,
  'today': '2026-11-21',
  'count': (rows ?? [_row(teacher: teacher)]).length,
  'next': null,
  'previous': null,
  'results': rows ?? [_row(teacher: teacher)],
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
            child: const Text('Abrir evaluaciones'),
            onPressed: () async {
              results.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => EvaluationsPage(
                      accessToken: 'synthetic-evaluations-token',
                      studentId: 1,
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-evaluations-token',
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
  await _tap(tester, find.text('Abrir evaluaciones'));
  return results;
}

Future<void> _create(WidgetTester tester) async {
  await _tap(tester, find.byKey(const ValueKey('evaluation-create')));
  await tester.enterText(
    find.byKey(const ValueKey('evaluation-criterion')),
    'Equilibrio en desplazamiento',
  );
  await tester.enterText(find.byKey(const ValueKey('evaluation-grade')), '5,5');
}

void main() {
  testWidgets(
    'Apoderada consulta notas e historial sin controles de escritura ni motivos internos',
    (tester) async {
      await _open(tester, (request) async {
        expect(request.method, 'GET');
        if (request.url.path.endsWith('/historial/'))
          return _json({
            'evaluation': _row(teacher: false),
            'count': 2,
            'next': null,
            'results': [
              {
                'id': 2,
                'action': 'corrected',
                'before_grade': '5.5',
                'after_grade': '6.0',
                'actor_name': 'Natalia Ferrada Rivas',
                'reason': null,
                'effective_at_display': '21/11/2026 15:05:00',
                'created_at_display': '21/11/2026 15:05:00',
              },
              {
                'id': 1,
                'action': 'created',
                'before_grade': null,
                'after_grade': '5.5',
                'actor_name': 'Natalia Ferrada Rivas',
                'reason': null,
                'effective_at_display': '21/11/2026 15:00:00',
                'created_at_display': '21/11/2026 15:00:00',
              },
            ],
          });
        return _json(_list(teacher: false));
      });
      expect(find.text('Nota: 5,5'), findsOneWidget);
      expect(find.text('Registrar evaluación'), findsNothing);
      expect(find.text('Corregir nota'), findsNothing);
      await _tap(tester, find.text('Historial de nota'));
      expect(find.text('5,5 → 6,0'), findsOneWidget);
      expect(find.text('Registro inicial: 5,5'), findsOneWidget);
      expect(find.textContaining('Motivo:'), findsNothing);
    },
  );

  testWidgets(
    'Registra nota con coma y fecha del servidor sin cambiar categoría o grupo',
    (tester) async {
      Map<String, dynamic>? command;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          command = jsonDecode(request.body);
          return _json(_row(), 201);
        }
        return _json(_list(rows: command == null ? [] : [_row()]));
      });
      await _create(tester);
      expect(find.text('Fecha: 21/11/2026'), findsOneWidget);
      await _tap(tester, find.byKey(const ValueKey('evaluation-save')));
      expect(command!['grade'], '5.5');
      expect(command!['evaluation_date'], '2026-11-21');
      expect(command!['student_revision'], 3);
      expect(command!.keys.toSet(), {
        'request_id',
        'grade',
        'student_revision',
        'evaluation_date',
        'criterion',
      });
      expect(find.text('Evaluación registrada.'), findsOneWidget);
      expect(find.text('Nota: 5,5'), findsOneWidget);
    },
  );

  testWidgets('Rechaza precisión inválida y exige motivo antes de corregir', (
    tester,
  ) async {
    var writes = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') writes++;
      return _json(_list());
    });
    await _create(tester);
    await tester.enterText(
      find.byKey(const ValueKey('evaluation-grade')),
      '5,55',
    );
    await _tap(tester, find.byKey(const ValueKey('evaluation-save')));
    expect(writes, 0);
    expect(find.textContaining('Ingresa una nota'), findsOneWidget);
    await _tap(tester, find.text('Volver'));
    await _tap(tester, find.text('Corregir nota'));
    await tester.enterText(
      find.byKey(const ValueKey('evaluation-grade')),
      '6,0',
    );
    await _tap(tester, find.byKey(const ValueKey('evaluation-save')));
    expect(writes, 0);
    expect(find.text('Indica el motivo de la corrección.'), findsOneWidget);
  });

  testWidgets(
    'Corrección confirmada conserva autora y permite consultar historial',
    (tester) async {
      Map<String, dynamic>? command;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          command = jsonDecode(request.body);
          return _json(_row(grade: '6.0', revision: 1));
        }
        return _json(
          _list(
            rows: [
              _row(
                grade: command == null ? '5.5' : '6.0',
                revision: command == null ? 0 : 1,
              ),
            ],
          ),
        );
      });
      await _tap(tester, find.text('Corregir nota'));
      await tester.enterText(
        find.byKey(const ValueKey('evaluation-grade')),
        '6,0',
      );
      await tester.enterText(
        find.byKey(const ValueKey('evaluation-reason')),
        'Corrección de digitación',
      );
      await _tap(tester, find.byKey(const ValueKey('evaluation-save')));
      expect(command!['grade'], '6.0');
      expect(command!['revision'], 0);
      expect(command!['reason'], 'Corrección de digitación');
      expect(find.text('Nota: 6,0'), findsOneWidget);
      expect(find.text('Docente: Natalia Ferrada Rivas'), findsOneWidget);
      expect(
        find.text('Nota corregida; historial conservado.'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'Conflicto de nota requiere actualizar y no se muestra como guardado',
    (tester) async {
      var writes = 0;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          writes++;
          return _json({'detail': 'Conflicto'}, 409);
        }
        return _json(_list());
      });
      await _tap(tester, find.text('Corregir nota'));
      await tester.enterText(
        find.byKey(const ValueKey('evaluation-grade')),
        '6,0',
      );
      await tester.enterText(
        find.byKey(const ValueKey('evaluation-reason')),
        'Revisión de digitación',
      );
      await _tap(tester, find.byKey(const ValueKey('evaluation-save')));
      expect(find.text('Actualizar lista'), findsOneWidget);
      expect(find.text('Guardar corrección'), findsNothing);
      expect(find.text('Nota corregida; historial conservado.'), findsNothing);
      await _tap(tester, find.text('Actualizar lista'));
      expect(find.text('Nota: 5,5'), findsOneWidget);
      expect(writes, 1);
    },
  );

  testWidgets(
    'Reintenta el mismo registro incierto incluso tras volver y actualizar',
    (tester) async {
      final writes = <String>[];
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          writes.add(request.body);
          return writes.length == 1
              ? _json({'detail': 'Indisponible'}, 503)
              : _json(_row());
        }
        return _json(_list(rows: writes.isEmpty ? [] : [_row()]));
      });
      await _create(tester);
      await _tap(tester, find.byKey(const ValueKey('evaluation-save')));
      expect(find.text('Reintentar envío'), findsOneWidget);
      await _tap(tester, find.text('Volver'));
      expect(find.text('Reintentar registro pendiente'), findsOneWidget);
      await _tap(tester, find.text('Reintentar registro pendiente'));
      expect(
        tester
            .widget<TextFormField>(
              find.byKey(const ValueKey('evaluation-grade')),
            )
            .enabled,
        isFalse,
      );
      await _tap(tester, find.byKey(const ValueKey('evaluation-save')));
      expect(writes.length, 2);
      expect(writes[1], writes[0]);
      expect(find.text('Evaluación registrada.'), findsOneWidget);
    },
  );

  testWidgets(
    'Una denegación nueva no revela el detalle guardado en la lista',
    (tester) async {
      await _open(
        tester,
        (request) async => request.url.path.endsWith('/historial/')
            ? _json({'detail': 'Denegado'}, 403)
            : _json(_list(teacher: false)),
      );
      expect(find.text('Equilibrio en desplazamiento'), findsOneWidget);
      await _tap(tester, find.text('Historial de nota'));
      expect(
        find.text('Tu cuenta no tiene permiso para esta evaluación.'),
        findsOneWidget,
      );
      expect(find.text('Equilibrio en desplazamiento'), findsNothing);
      expect(find.text('Nota: 5,5'), findsNothing);
    },
  );

  testWidgets(
    'Sesión vencida sale y fallo al actualizar oculta información anterior',
    (tester) async {
      var gets = 0;
      final results = await _open(tester, (request) async {
        gets++;
        return gets == 1
            ? _json(_list())
            : _json({'detail': 'No disponible'}, gets == 2 ? 503 : 401);
      });
      await _tap(tester, find.text('Actualizar'));
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      expect(find.text('Nota: 5,5'), findsNothing);
      expect(find.text('Registrar evaluación'), findsNothing);
      expect(
        find.text('Sin evaluaciones registradas para tu consulta.'),
        findsNothing,
      );
      await _tap(tester, find.text('Actualizar'));
      expect(results, [true]);
      expect(find.text('Abrir evaluaciones'), findsOneWidget);
    },
  );
}
