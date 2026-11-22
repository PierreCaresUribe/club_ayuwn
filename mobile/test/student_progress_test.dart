import 'dart:convert';

import 'package:club_ayuwn/student_progress_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
String _id(int index) =>
    '00000000-0000-4000-8000-${index.toString().padLeft(12, '0')}';
Map<String, dynamic> _row(int index, String status) => {
  'id': _id(index),
  'group_name': 'Grupo Mañana',
  'starts_at_display': '21/11/2026 17:00:00',
  'ends_at_display': '21/11/2026 18:00:00',
  'status': status,
  'status_name': {
    'present': 'Presente',
    'absent': 'Ausente',
    'pending': 'Sin confirmar',
    'cancelled': 'Cancelada',
    'future': 'Programada',
    'review': 'Requiere revisión',
  }[status],
  'included_in_percentage': ['present', 'absent'].contains(status),
  'attendance_id': status == 'present' || status == 'absent'
      ? _id(index + 100)
      : null,
};
Map<String, dynamic> _body({
  bool empty = false,
  bool pendingOnly = false,
  bool teacher = false,
  int? page,
  String? from,
  String? to,
}) {
  final paged = page != null;
  final counts = empty
      ? {
          'present': 0,
          'absent': 0,
          'pending': 0,
          'cancelled': 0,
          'future': 0,
          'review': 0,
        }
      : pendingOnly
      ? {
          'present': 0,
          'absent': 0,
          'pending': 1,
          'cancelled': 0,
          'future': 0,
          'review': 0,
        }
      : paged
      ? {
          'present': 21,
          'absent': 0,
          'pending': 0,
          'cancelled': 0,
          'future': 0,
          'review': 0,
        }
      : {
          'present': 1,
          'absent': 1,
          'pending': 1,
          'cancelled': 1,
          'future': 1,
          'review': 0,
        };
  final denominator = counts['present']! + counts['absent']!;
  return {
    'student': {
      'id': 1,
      'display_name': 'Emilia Rojas Solís',
      'category': 'PREPARACION',
      'category_name': 'Preparación',
      'group_name': 'Grupo Mañana',
    },
    'period': {
      'from_date': from ?? '2026-10-24',
      'to_date': to ?? '2026-11-22',
      'today': '2026-11-22',
      'max_days': 366,
    },
    'summary': {
      ...counts,
      'numerator': counts['present'],
      'denominator': denominator,
      'percentage': denominator == 0
          ? null
          : paged
          ? '100.0'
          : '50.0',
      'formula': 'Presentes / (presentes + ausentes) × 100',
      'scope_name': teacher
          ? 'Clases de grupos actualmente autorizados'
          : 'Clases elegibles de esta alumna',
      'exclusions': 'Se excluyen canceladas, programadas, sin confirmar y registros que requieren revisión.',
    },
    'count': counts.values.fold<int>(0, (a, b) => a + b),
    'next': paged && page == 1 ? 'https://example.invalid/foreign-api/' : null,
    'results': empty
        ? []
        : pendingOnly
        ? [_row(1, 'pending')]
        : paged
        ? [
            for (var i = page == 1 ? 1 : 21; i <= (page == 1 ? 20 : 21); i++)
              _row(i, 'present'),
          ]
        : [
            _row(1, 'present'),
            _row(2, 'absent'),
            _row(3, 'pending'),
            _row(4, 'cancelled'),
            _row(5, 'future'),
          ],
    'consulted_at_display': '22/11/2026 12:30:00',
  };
}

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
            child: const Text('Abrir progreso'),
            onPressed: () async {
              results.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => StudentProgressPage(
                      accessToken: 'synthetic-progress-token',
                      studentId: 1,
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(request.method, 'GET');
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-progress-token',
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
  await _tap(tester, find.text('Abrir progreso'));
  return results;
}

void main() {
  testWidgets(
    'Muestra porcentaje reproducible con pendientes y canceladas separadas',
    (tester) async {
      await _open(tester, (request) async => _json(_body()));
      expect(find.text('1 de 2 clases confirmadas (50,0 %).'), findsOneWidget);
      expect(find.text('Presentes: 1'), findsOneWidget);
      expect(find.text('Ausentes: 1'), findsOneWidget);
      expect(find.text('Sin confirmar: 1'), findsOneWidget);
      expect(find.text('Canceladas: 1'), findsOneWidget);
      expect(find.text('Programadas: 1'), findsOneWidget);
      expect(
        find.text('Presentes / (presentes + ausentes) × 100'),
        findsOneWidget,
      );
      expect(find.text('Última consulta: 22/11/2026 12:30:00'), findsOneWidget);
      expect(find.text('Fuera del porcentaje.'), findsNWidgets(3));
    },
  );
  testWidgets('Sin marcas confirmadas no inventa ausencia ni cero por ciento', (
    tester,
  ) async {
    await _open(tester, (request) async => _json(_body(pendingOnly: true)));
    expect(
      find.text('Sin porcentaje: no hay marcas confirmadas en este período.'),
      findsOneWidget,
    );
    expect(find.text('Ausentes: 0'), findsOneWidget);
    expect(find.textContaining('(0,0 %)'), findsNothing);
  });
  testWidgets('Hace visible el alcance limitado de una docente', (
    tester,
  ) async {
    await _open(tester, (request) async => _json(_body(teacher: true)));
    expect(
      find.text('Clases de grupos actualmente autorizados'),
      findsOneWidget,
    );
  });
  testWidgets(
    'Filtra este mes con la fecha del servidor y no la del dispositivo',
    (tester) async {
      final queries = <Map<String, String>>[];
      await _open(tester, (request) async {
        queries.add(request.url.queryParameters);
        return _json(
          _body(
            from: request.url.queryParameters['from_date'],
            to: request.url.queryParameters['to_date'],
          ),
        );
      });
      await _tap(tester, find.byTooltip('Elegir período'));
      await _tap(tester, find.text('Este mes'));
      expect(queries.last['from_date'], '2026-11-01');
      expect(queries.last['to_date'], '2026-11-22');
      expect(find.text('01/11/2026 – 22/11/2026'), findsOneWidget);
    },
  );
  testWidgets(
    'La segunda página conserva el resumen global y no sigue una URL ajena',
    (tester) async {
      final pages = <String?>[];
      await _open(tester, (request) async {
        final page = request.url.queryParameters['page'];
        pages.add(page);
        return _json(_body(page: int.parse(page!)));
      });
      expect(
        find.text('21 de 21 clases confirmadas (100,0 %).'),
        findsOneWidget,
      );
      await _tap(tester, find.byTooltip('Página siguiente'));
      expect(pages, ['1', '2']);
      expect(find.text('Página 2'), findsOneWidget);
      expect(
        find.text('21 de 21 clases confirmadas (100,0 %).'),
        findsOneWidget,
      );
    },
  );
  testWidgets('Un fallo borra datos anteriores y una sesión vencida sale', (
    tester,
  ) async {
    var requests = 0;
    final results = await _open(tester, (request) async {
      requests++;
      return requests == 1
          ? _json(_body())
          : _json({'detail': 'Error'}, requests == 2 ? 503 : 401);
    });
    await _tap(tester, find.text('Actualizar'));
    expect(find.text('Emilia Rojas Solís'), findsNothing);
    expect(find.text('1 de 2 clases confirmadas (50,0 %).'), findsNothing);
    expect(
      find.text('No hay clases elegibles en el período seleccionado.'),
      findsNothing,
    );
    expect(find.text('Última consulta: 22/11/2026 12:30:00'), findsNothing);
    await _tap(tester, find.text('Actualizar'));
    expect(results, [true]);
  });
  testWidgets(
    'Consulta evaluaciones y categoría existentes revalidando cada destino',
    (tester) async {
      final paths = <String>[];
      await _open(tester, (request) async {
        paths.add(request.url.path);
        if (request.url.path.endsWith('/evaluaciones/'))
          return _json({
            'student': {
              'id': 1,
              'display_name': 'Emilia Rojas Solís',
              'revision': 1,
            },
            'can_create': false,
            'today': '2026-11-22',
            'results': [],
            'count': 0,
            'next': null,
          });
        if (request.url.path.endsWith('/categoria/'))
          return _json({
            'student': {
              'id': 1,
              'display_name': 'Emilia Rojas Solís',
              'revision': 1,
              'category': 'PREPARACION',
              'category_name': 'Preparación',
            },
            'can_change': false,
            'categories': [
              {'code': 'INICIO', 'name': 'Inicio'},
              {'code': 'INTERMEDIO', 'name': 'Intermedio'},
              {'code': 'PREPARACION', 'name': 'Preparación'},
              {'code': 'FEDERADA', 'name': 'Federada'},
            ],
            'results': [],
            'count': 0,
            'next': null,
          });
        return _json(_body(empty: true));
      });
      await _tap(tester, find.byKey(const ValueKey('progress-evaluations')));
      expect(
        find.text('Sin evaluaciones registradas para tu consulta.'),
        findsOneWidget,
      );
      expect(find.text('Registrar evaluación'), findsNothing);
      await _tap(tester, find.byType(BackButton));
      await _tap(tester, find.byKey(const ValueKey('progress-categories')));
      expect(find.text('Categoría actual: Preparación'), findsOneWidget);
      expect(find.text('Cambiar categoría'), findsNothing);
      expect(paths, contains('/api/alumnas/1/evaluaciones/'));
      expect(paths, contains('/api/alumnas/1/categoria/'));
    },
  );
  testWidgets(
    'Una clase recién denegada no abre un detalle guardado y revalida al volver',
    (tester) async {
      var revoked = false;
      await _open(tester, (request) async {
        if (request.url.path.endsWith('/asistencia/')) {
          revoked = true;
          return _json({'detail': 'Denegado'}, 403);
        }
        return revoked ? _json({'detail': 'Denegado'}, 403) : _json(_body());
      });
      await _tap(tester, find.byKey(ValueKey('progress-session-${_id(1)}')));
      expect(
        find.text('No tienes permiso para esta asistencia.'),
        findsOneWidget,
      );
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      await _tap(tester, find.byType(BackButton));
      expect(
        find.text(
          'Tu cuenta no tiene permiso para consultar el progreso de esta alumna.',
        ),
        findsOneWidget,
      );
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      expect(find.text('1 de 2 clases confirmadas (50,0 %).'), findsNothing);
    },
  );
}
