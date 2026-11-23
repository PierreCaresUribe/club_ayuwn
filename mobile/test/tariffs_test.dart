import 'dart:convert';

import 'package:club_ayuwn/tariffs_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> _row({
  int? amount = 30000,
  String kind = 'group',
  int revision = 1,
}) => {
  'id': '00000000-0000-4000-8000-000000000001',
  'target_id': 1,
  'target_name': kind == 'group' ? 'Grupo Mañana' : 'Emilia Rojas Solís',
  'kind': kind,
  'month': '2026-11',
  'amount': amount,
  'revision': revision,
  'updated_at_display': '22/11/2026 17:00:00',
};
Map<String, dynamic> _list({
  List<Map<String, dynamic>> rows = const [],
  bool next = false,
}) => {
  'results': rows,
  'month': '2026-11',
  'kind': 'group',
  'count': rows.length,
  'next': next ? 'https://foreign.invalid/path/' : null,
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
            onPressed: () async {
              final result = await Navigator.push<bool>(
                context,
                MaterialPageRoute(
                  builder: (_) => TariffsPage(
                    accessToken: 'synthetic-token',
                    clientFactory: () => MockClient((request) async {
                      expect(request.followRedirects, isFalse);
                      expect(request.url.host, 'club-ayuwn.onrender.com');
                      expect(
                        request.headers['Authorization'],
                        'Bearer synthetic-token',
                      );
                      return handler(request);
                    }),
                  ),
                ),
              );
              results.add(result);
            },
            child: const Text('Abrir tarifas'),
          ),
        ),
      ),
    ),
  );
  await _tap(tester, find.text('Abrir tarifas'));
  return results;
}

http.Response _target({Map<String, dynamic>? row, int? preview}) => _json({
  'tariff': row,
  'target': {'id': 1, 'name': row?['target_name'] ?? 'Emilia Rojas Solís'},
  'month': '2026-11',
  'preview': {
    'amount': preview,
    'source': preview == null ? 'missing' : 'group',
  },
});
Future<void> _newIndividual(WidgetTester tester) async {
  await _tap(tester, find.text('Excepciones'));
  await _tap(tester, find.text('Configurar excepción individual'));
  await _tap(tester, find.text('Emilia Rojas Solís').last);
}

void main() {
  testWidgets(
    'Elegir vigencia dentro del formulario consulta revisión del nuevo mes y actualiza el filtro tras guardar',
    (tester) async {
      Map<String, dynamic>? posted;
      final consulted = <String?>[];
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({
            'tariff': {..._row(amount: 55000, revision: 5), 'month': '2027-12'},
            'receipt': {'amount': 55000},
          }, 201);
        }
        if (request.url.path.contains('destino')) {
          final month = request.url.queryParameters['month'];
          consulted.add(month);
          return _json({
            'month': month,
            'tariff': {
              ..._row(
                amount: month == '2027-12' ? 45000 : 30000,
                revision: month == '2027-12' ? 4 : 1,
              ),
              'month': month,
            },
          });
        }
        return _json({
          ..._list(rows: [_row()]),
          'month': request.url.queryParameters['month'] ?? '2026-11',
        });
      });
      await _tap(tester, find.text('Modificar'));
      await _tap(tester, find.text('Noviembre de 2026'));
      await _tap(tester, find.byType(DropdownButtonFormField<int>));
      await _tap(tester, find.text('Diciembre').last);
      await tester.enterText(find.widgetWithText(TextFormField, 'Año'), '2027');
      await _tap(tester, find.text('Usar este mes'));
      expect(
        tester
            .widget<TextFormField>(
              find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
            )
            .controller!
            .text,
        '45000',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
        '55000',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Motivo del cambio'),
        'Actualización para diciembre',
      );
      await _tap(tester, find.text('Guardar tarifa'));
      expect(consulted, ['2026-11', '2027-12']);
      expect(posted!['month'], '2027-12');
      expect(posted!['revision'], 4);
      expect(find.text('Filtrar por mes: Diciembre de 2027'), findsOneWidget);
    },
  );

  testWidgets(
    'Cancelar elección del mes conserva monto y revisión del formulario',
    (tester) async {
      Map<String, dynamic>? posted;
      var targetQueries = 0;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({
            'tariff': _row(amount: 35000, revision: 2),
            'receipt': {'amount': 35000},
          }, 201);
        }
        if (request.url.path.contains('destino')) {
          targetQueries++;
          return _target(row: _row());
        }
        return _json(_list(rows: [_row()]));
      });
      await _tap(tester, find.text('Modificar'));
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
        '35000',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Motivo del cambio'),
        'Cambio de monto',
      );
      await _tap(tester, find.text('Noviembre de 2026'));
      await tester.enterText(find.widgetWithText(TextFormField, 'Año'), '2027');
      await _tap(tester, find.text('Cancelar'));
      await _tap(tester, find.text('Guardar tarifa'));
      expect(targetQueries, 1);
      expect(posted!['month'], '2026-11');
      expect(posted!['revision'], 1);
      expect(posted!['amount'], 35000);
    },
  );
  testWidgets(
    'Configura beca cero como monto individual con mes del servidor',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({
            'tariff': _row(amount: 0, kind: 'student'),
            'receipt': {'amount': 0},
          }, 201);
        }
        if (request.url.path.contains('opciones'))
          return _json({
            'results': [
              {'id': 1, 'name': 'Emilia Rojas Solís'},
            ],
            'next': null,
          });
        if (request.url.path.contains('destino'))
          return _target(preview: 30000);
        return _json(_list());
      });
      await _newIndividual(tester);
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
        '0',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Motivo del cambio'),
        'Beca completa del prototipo',
      );
      await _tap(tester, find.text('Guardar tarifa'));
      expect(posted!['amount'], 0);
      expect(posted!['kind'], 'student');
      expect(posted!['month'], '2026-11');
      expect(posted!['revision'], 0);
      expect(posted!.containsKey('actor_id'), isFalse);
    },
  );

  testWidgets('Cancelar no configura una tarifa ni deja envío pendiente', (
    tester,
  ) async {
    int posts = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') posts++;
      if (request.url.path.contains('opciones'))
        return _json({
          'results': [
            {'id': 1, 'name': 'Emilia Rojas Solís'},
          ],
          'next': null,
        });
      if (request.url.path.contains('destino')) return _target();
      return _json(_list());
    });
    await _newIndividual(tester);
    await _tap(tester, find.text('Cerrar'));
    expect(posts, 0);
    expect(find.text('Reintentar envío pendiente'), findsNothing);
  });

  testWidgets(
    'Retirar beca envía null y conserva revisión, no confunde cero con ausencia',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({
            'tariff': _row(amount: null, kind: 'student', revision: 2),
            'receipt': {'amount': null},
          }, 201);
        }
        if (request.url.path.contains('destino'))
          return _target(row: _row(amount: 0, kind: 'student'), preview: 0);
        return _json(
          _list(
            rows: request.url.queryParameters['kind'] == 'student'
                ? [_row(amount: 0, kind: 'student')]
                : [],
          ),
        );
      });
      await _tap(tester, find.text('Excepciones'));
      expect(find.text(r'$0 CLP · Beca completa'), findsOneWidget);
      await _tap(tester, find.text('Modificar'));
      await _tap(tester, find.text('Quitar excepción y usar tarifa del grupo'));
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Motivo del cambio'),
        'Fin de beca ficticia',
      );
      await _tap(tester, find.text('Guardar tarifa'));
      expect(posted!['amount'], isNull);
      expect(posted!['revision'], 1);
    },
  );

  testWidgets(
    'Pérdida de respuesta conserva cuerpo e identificador tras cerrar y reabrir',
    (tester) async {
      final bodies = <String>[];
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          bodies.add(request.body);
          if (bodies.length == 1)
            throw http.ClientException('synthetic disconnected');
          return _json({
            'tariff': _row(amount: 0, kind: 'student'),
            'receipt': {'amount': 0},
          }, 200);
        }
        if (request.url.path.contains('opciones'))
          return _json({
            'results': [
              {'id': 1, 'name': 'Emilia Rojas Solís'},
            ],
            'next': null,
          });
        if (request.url.path.contains('destino')) return _target();
        return _json(_list());
      });
      await _newIndividual(tester);
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
        '0',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Motivo del cambio'),
        'Beca ficticia',
      );
      await _tap(tester, find.text('Guardar tarifa'));
      await _tap(tester, find.text('Cerrar'));
      await _tap(tester, find.text('Reintentar envío pendiente'));
      expect(
        tester
            .widget<OutlinedButton>(
              find.widgetWithText(OutlinedButton, 'Noviembre de 2026'),
            )
            .onPressed,
        isNull,
      );
      expect(
        tester
            .widget<TextFormField>(
              find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
            )
            .enabled,
        isFalse,
      );
      await _tap(tester, find.text('Reintentar el mismo envío'));
      expect(bodies.length, 2);
      expect(bodies[0], bodies[1]);
      expect(find.text('Reintentar envío pendiente'), findsNothing);
    },
  );

  testWidgets('Conflicto exige actualizar y no se informa como guardado', (
    tester,
  ) async {
    int gets = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') return _json({'detail': 'conflict'}, 409);
      if (request.url.path.contains('destino')) return _target(row: _row());
      gets++;
      return _json(_list(rows: [_row()]));
    });
    await _tap(tester, find.text('Modificar'));
    await tester.enterText(
      find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
      '35000',
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, 'Motivo del cambio'),
      'Actualización ficticia',
    );
    await _tap(tester, find.text('Guardar tarifa'));
    expect(find.textContaining('La tarifa cambió'), findsOneWidget);
    await _tap(tester, find.text('Cerrar y actualizar'));
    expect(gets, 2);
  });

  testWidgets(
    'Denegación al abrir historial retira también la lista previamente visible',
    (tester) async {
      await _open(
        tester,
        (request) async => request.url.path.contains('historial')
            ? _json({'detail': 'denied'}, 403)
            : _json(_list(rows: [_row()])),
      );
      await _tap(tester, find.text('Historial'));
      await _tap(tester, find.text('Cerrar'));
      expect(find.text('Grupo Mañana'), findsNothing);
      expect(find.textContaining('Solo Administración'), findsOneWidget);
    },
  );

  testWidgets(
    'La paginación usa el origen configurado aunque next indique otro host',
    (tester) async {
      final pages = <String?>[];
      await _open(tester, (request) async {
        pages.add(request.url.queryParameters['page']);
        return _json(_list(next: pages.length == 1));
      });
      await _tap(tester, find.text('Siguiente'));
      expect(pages, ['1', '2']);
    },
  );

  testWidgets(
    'Sesión vencida durante el formulario vuelve al inicio y descarta datos',
    (tester) async {
      final results = await _open(tester, (request) async {
        if (request.method == 'POST') return _json({'detail': 'expired'}, 401);
        if (request.url.path.contains('destino')) return _target(row: _row());
        return _json(_list(rows: [_row()]));
      });
      await _tap(tester, find.text('Modificar'));
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto mensual en CLP'),
        '35000',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Motivo del cambio'),
        'Actualización ficticia',
      );
      await _tap(tester, find.text('Guardar tarifa'));
      expect(results, [true]);
      expect(find.text('Abrir tarifas'), findsOneWidget);
      expect(find.text('Grupo Mañana'), findsNothing);
    },
  );
}
