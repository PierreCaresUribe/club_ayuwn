import 'dart:convert';

import 'package:club_ayuwn/student_group_periods_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Object _body({bool next = false, bool secondPage = false}) => {
  'student': {'id': 1, 'display_name': 'Emilia Rojas Solís'},
  'count': 21,
  'next': next ? 'https://example.invalid/untrusted-pagination/' : null,
  'results': [
    {
      'id': secondPage ? 1 : 2,
      'group_name': secondPage ? 'Grupo Mañana' : 'Grupo Tarde',
      'starts_at_display': '20/11/2026 18:00:00',
      'ends_at_display': secondPage ? '20/11/2026 19:00:00' : null,
      'origin': secondPage ? 'initialization' : 'transfer',
      'origin_name': secondPage ? 'Inicialización del prototipo' : 'Traslado',
      'opened_by_name': secondPage ? 'Sistema' : 'admin_demo',
      'closed_by_name': secondPage ? 'admin_demo' : null,
      'start_reason': 'Registro de prueba',
      'end_reason': secondPage ? 'Traslado revisado' : '',
    },
  ],
};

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
            child: const Text('Abrir períodos'),
            onPressed: () async {
              results.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => StudentGroupPeriodsPage(
                      accessToken: 'synthetic-period-token',
                      studentId: 1,
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(
                          request.url.path,
                          '/api/alumnas/1/periodos-grupo/',
                        );
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-period-token',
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
  await tester.tap(find.text('Abrir períodos'));
  await tester.pumpAndSettle();
  return results;
}

void main() {
  testWidgets('Muestra períodos y pagina usando el servidor configurado', (
    tester,
  ) async {
    final pages = <String?>[];
    await _open(tester, (request) async {
      pages.add(request.url.queryParameters['page']);
      return _json(
        _body(next: pages.length == 1, secondPage: pages.length > 1),
      );
    });
    expect(find.text('Grupo Tarde'), findsOneWidget);
    expect(find.text('Vigente'), findsOneWidget);
    await tester.tap(find.byTooltip('Página siguiente'));
    await tester.pumpAndSettle();
    expect(pages, ['1', '2']);
    expect(find.text('Grupo Mañana'), findsOneWidget);
    expect(find.text('Hasta: 20/11/2026 19:00:00'), findsOneWidget);
    expect(find.textContaining('no indica la fecha original'), findsOneWidget);
  });

  for (final status in [403, 503]) {
    testWidgets(
      'Una respuesta $status elimina los períodos anteriores y muestra error',
      (tester) async {
        var calls = 0;
        await _open(
          tester,
          (_) async => ++calls == 1 ? _json(_body()) : _json({}, status),
        );
        expect(find.text('Grupo Tarde'), findsOneWidget);
        await tester.tap(find.text('Actualizar'));
        await tester.pumpAndSettle();
        expect(find.text('Grupo Tarde'), findsNothing);
        expect(
          find.textContaining('No hay períodos registrados'),
          findsNothing,
        );
        expect(
          find.text(
            status == 403
                ? 'Tu cuenta no tiene permiso para consultar estos períodos.'
                : 'No se pudieron consultar los períodos.',
          ),
          findsOneWidget,
        );
      },
    );
  }

  testWidgets('Una sesión vencida devuelve la señal de expiración', (
    tester,
  ) async {
    final results = await _open(tester, (_) async => _json({}, 401));
    expect(results, [true]);
    expect(find.byType(StudentGroupPeriodsPage), findsNothing);
  });
}
