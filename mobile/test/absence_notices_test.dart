import 'dart:convert';

import 'package:club_ayuwn/absence_notices_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> _notice([int index = 1]) => {
  'id': '00000000-0000-4000-8000-${index.toString().padLeft(12, '0')}',
  'student_id': 1,
  'student_name': 'Emilia Rojas Solís',
  'periods': [
    {
      'from_date': '2026-11-22',
      'to_date': '2026-11-22',
      'from_date_display': '22/11/2026',
      'to_date_display': '22/11/2026',
    },
  ],
  'scope_label': 'Fechas informadas',
  'reported_at_display': '22/11/2026 15:00:00',
  'author_name': 'Camila Solís Leiva',
  'timing': 'same_day',
  'timing_name': 'Aviso del mismo día',
  'reason': '',
  'source': 'app',
};
Map<String, dynamic> _body({
  bool notify = true,
  List<Map<String, dynamic>> rows = const [],
  bool next = false,
  int? total,
}) => {
  'students': [
    {'id': 1, 'name': 'Emilia Rojas Solís', 'can_notify': notify},
    {'id': 2, 'name': 'Martina Rojas Solís', 'can_notify': false},
  ],
  'can_create': notify,
  'today': '2026-11-22',
  'results': rows,
  'count': total ?? rows.length,
  'next': next ? 'https://example.invalid/foreign-api/' : null,
};
Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<List<bool?>> _open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler, {
  int? initial = 1,
}) async {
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
            child: const Text('Abrir ausencias'),
            onPressed: () async {
              results.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => AbsenceNoticesPage(
                      accessToken: 'synthetic-absence-token',
                      initialStudentId: initial,
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(request.url.path, '/api/ausencias/');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-absence-token',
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
  await _tap(tester, find.text('Abrir ausencias'));
  return results;
}

void main() {
  testWidgets(
    'Docente consulta fechas autorizadas sin registro ni motivo privado',
    (tester) async {
      await _open(tester, (request) async {
        expect(request.method, 'GET');
        return _json(
          _body(
            notify: false,
            rows: [
              {
                ..._notice(),
                'scope_label': 'Fechas de grupos autorizados',
                'reason': null,
              },
            ],
          ),
        );
      });
      expect(find.text('Fechas de grupos autorizados'), findsOneWidget);
      expect(find.text('22/11/2026 – 22/11/2026'), findsOneWidget);
      expect(find.byKey(const ValueKey('absence-create')), findsNothing);
      expect(find.textContaining('Motivo:'), findsNothing);
    },
  );
  testWidgets('Consultar no permite registrar sin facultad de justificar', (
    tester,
  ) async {
    await _open(tester, (request) async {
      expect(request.method, 'GET');
      return _json(_body(notify: false));
    });
    expect(find.byKey(const ValueKey('absence-create')), findsNothing);
    expect(
      find.text(
        'Solo un apoderado con tutela vigente y facultad para justificar puede registrar avisos.',
      ),
      findsOneWidget,
    );
  });
  testWidgets(
    'Registra sin motivo usando fecha del servidor sin adjuntos ni campos docentes',
    (tester) async {
      Map<String, dynamic>? command;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          command = jsonDecode(request.body);
          return _json(_notice(), 201);
        }
        return _json(_body(rows: command == null ? [] : [_notice()]));
      });
      await _tap(tester, find.byKey(const ValueKey('absence-create')));
      expect(find.text('22/11/2026 – 22/11/2026'), findsOneWidget);
      await _tap(tester, find.byKey(const ValueKey('absence-save')));
      expect(command!.keys.toSet(), {
        'request_id',
        'student_id',
        'from_date',
        'to_date',
        'reason',
      });
      expect(command!['student_id'], 1);
      expect(command!['from_date'], '2026-11-22');
      expect(command!['reason'], '');
      expect(
        find.text('Aviso registrado. La asistencia docente se conserva.'),
        findsOneWidget,
      );
      expect(find.text('Registrado: 22/11/2026 15:00:00'), findsOneWidget);
    },
  );
  testWidgets('Exige seleccionar alumna y permite volver sin enviar', (
    tester,
  ) async {
    var writes = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') writes++;
      return _json(_body());
    }, initial: null);
    await _tap(tester, find.byKey(const ValueKey('absence-create')));
    await _tap(tester, find.byKey(const ValueKey('absence-save')));
    expect(find.text('Selecciona una alumna autorizada.'), findsOneWidget);
    expect(writes, 0);
    await _tap(tester, find.text('Volver'));
    expect(writes, 0);
  });
  testWidgets(
    'Resultado incierto conserva UUID y contenido al volver y reintentar',
    (tester) async {
      final writes = <String>[];
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          writes.add(request.body);
          return writes.length == 1
              ? _json({'detail': 'Indisponible'}, 503)
              : _json(_notice());
        }
        return _json(_body(rows: writes.isEmpty ? [] : [_notice()]));
      });
      await _tap(tester, find.byKey(const ValueKey('absence-create')));
      await _tap(tester, find.byKey(const ValueKey('absence-save')));
      expect(find.text('Reintentar envío'), findsOneWidget);
      await _tap(tester, find.text('Volver'));
      await _tap(tester, find.text('Reintentar aviso pendiente'));
      expect(
        tester
            .widget<TextFormField>(find.byKey(const ValueKey('absence-reason')))
            .enabled,
        isFalse,
      );
      await _tap(tester, find.byKey(const ValueKey('absence-save')));
      expect(writes.length, 2);
      expect(writes[1], writes[0]);
    },
  );
  testWidgets('Un duplicado exige consultar sin anunciar registro exitoso', (
    tester,
  ) async {
    var conflict = false;
    await _open(tester, (request) async {
      if (request.method == 'POST') {
        conflict = true;
        return _json({'detail': 'Duplicado'}, 409);
      }
      return _json(_body(rows: conflict ? [_notice()] : []));
    });
    await _tap(tester, find.byKey(const ValueKey('absence-create')));
    await _tap(tester, find.byKey(const ValueKey('absence-save')));
    expect(find.text('Consultar avisos'), findsOneWidget);
    expect(
      find.text('Aviso registrado. La asistencia docente se conserva.'),
      findsNothing,
    );
    await _tap(tester, find.text('Consultar avisos'));
    expect(find.text('Aviso del mismo día'), findsOneWidget);
  });
  testWidgets(
    'Denegación retira datos anteriores y sesión vencida cierra la pantalla',
    (tester) async {
      var requests = 0;
      final results = await _open(tester, (request) async {
        requests++;
        return requests == 1
            ? _json(_body(rows: [_notice()]))
            : _json({'detail': 'Denegado'}, requests == 2 ? 403 : 401);
      });
      await _tap(tester, find.text('Actualizar'));
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      expect(find.text('Registrado: 22/11/2026 15:00:00'), findsNothing);
      expect(find.byKey(const ValueKey('absence-create')), findsNothing);
      expect(
        find.text('No hay avisos de ausencia para esta consulta.'),
        findsNothing,
      );
      await _tap(tester, find.text('Actualizar'));
      expect(results, [true]);
    },
  );
  testWidgets('Paginar conserva el host configurado y el filtro de alumna', (
    tester,
  ) async {
    final pages = <String?>[];
    await _open(tester, (request) async {
      final page = request.url.queryParameters['page'];
      pages.add(page);
      expect(request.url.queryParameters['student_id'], '1');
      return _json(
        _body(
          rows: [
            for (
              var i = page == '1' ? 1 : 21;
              i <= (page == '1' ? 20 : 21);
              i++
            )
              _notice(i),
          ],
          next: page == '1',
          total: 21,
        ),
      );
    });
    await _tap(tester, find.byTooltip('Página siguiente'));
    expect(pages, ['1', '2']);
    expect(find.text('Página 2'), findsOneWidget);
  });
}
