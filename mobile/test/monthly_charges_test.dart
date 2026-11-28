import 'dart:convert';

import 'package:club_ayuwn/monthly_charges_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> _charge({int amount = 30000}) => {
  'id': '00000000-0000-4000-8000-000000000001',
  'student_id': 1,
  'student_name': 'Emilia Rojas Solís',
  'month': '2026-11',
  'amount': amount,
  'base_amount': amount == 0 ? 0 : 30000,
  'covered_days': 30,
  'days_in_month': 30,
  'due_date': '2026-11-27',
  'status_name': amount == 0 ? 'Beca completa' : 'Pendiente',
  'issued_at_display': '22/11/2026 16:00:00',
  'late_issue': true,
};
Map<String, dynamic> _list({
  bool root = true,
  List<Map<String, dynamic>> rows = const [],
  bool next = false,
}) => {
  'results': rows,
  'can_issue': root,
  if (!root) 'consolidated': true,
  if (!root)
    'summary': {
      'payable_amount': rows.fold<int>(
        0,
        (total, row) => total + (row['amount'] as int),
      ),
      'overdue_amount': 0,
      'scheduled_amount': 0,
    },
  'current_month': '2026-11',
  'default_due_day': 5,
  'count': rows.length,
  'next': next ? 'https://foreign.invalid/' : null,
};
Map<String, dynamic> _preview({int amount = 30000}) => {
  'can_issue': true,
  'existing': null,
  'message': 'Revisa el cálculo antes de emitir.',
  'preview_token': 'synthetic-signed-preview',
  'calculation': {
    'month': '2026-11-01',
    'amount': amount,
    'base_amount': amount == 0 ? 0 : 30000,
    'covered_days': 30,
    'days_in_month': 30,
    'due_date': '2026-11-27',
    'source': amount == 0 ? 'student' : 'group',
    'late_issue': true,
  },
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
                  builder: (_) => MonthlyChargesPage(
                    accessToken: 'synthetic-charge-token',
                    clientFactory: () => MockClient((request) async {
                      expect(request.followRedirects, isFalse);
                      expect(request.url.host, 'club-ayuwn.onrender.com');
                      expect(
                        request.headers['Authorization'],
                        'Bearer synthetic-charge-token',
                      );
                      return handler(request);
                    }),
                  ),
                ),
              );
              results.add(result);
            },
            child: const Text('Abrir mensualidades'),
          ),
        ),
      ),
    ),
  );
  await _tap(tester, find.text('Abrir mensualidades'));
  return results;
}

http.Response? _defaults(http.Request request) {
  if (request.url.path.contains('opciones'))
    return _json({
      'results': [
        {'id': 1, 'name': 'Emilia Rojas Solís'},
      ],
      'next': null,
    });
  if (request.url.path.contains('vista-previa')) return _json(_preview());
  return null;
}

Future<void> _start(WidgetTester tester) async {
  await _tap(tester, find.text('Generar mensualidad'));
  await _tap(tester, find.text('Emilia Rojas Solís').last);
}

void main() {
  testWidgets(
    'Administración no ofrece registrar transferencias en cobros pendientes',
    (tester) async {
      await _open(
        tester,
        (_) async => _json(
          _list(
            rows: [
              {..._charge(), 'payable': true},
            ],
          ),
        ),
      );
      expect(find.text('Registrar transferencia'), findsNothing);
      expect(find.text('Ver transferencia histórica'), findsNothing);
    },
  );

  testWidgets(
    'Administración conserva consulta de una transferencia histórica',
    (tester) async {
      const identifier = '00000000-0000-4000-8000-000000000002';
      final calls = <String>[];
      await _open(tester, (request) async {
        calls.add(request.method);
        if (request.url.path == '/api/pagos/transferencias/$identifier/') {
          return _json({
            'transfer': {
              'id': identifier,
              'charge_id': _charge()['id'],
              'kind': 'monthly',
              'amount': 30000,
              'currency': 'CLP',
              'method': 'bank_transfer',
              'is_test': true,
              'reference': 'DEMO-HISTORICA',
              'received_on': '2026-11-24',
              'verified_at_display': '24/11/2026 16:00:00',
            },
          });
        }
        return _json(
          _list(
            rows: [
              {..._charge(), 'transfer_id': identifier, 'payable': false},
            ],
          ),
        );
      });
      await _tap(tester, find.text('Ver transferencia histórica'));
      expect(find.text('Referencia: DEMO-HISTORICA'), findsOneWidget);
      expect(calls.every((method) => method == 'GET'), isTrue);
      expect(find.text('Registrar transferencia'), findsNothing);
    },
  );

  testWidgets(
    'Mis cobros muestra extraordinarios junto a mensualidades y separa totales futuros sin menú adicional',
    (tester) async {
      await _open(
        tester,
        (request) async => _json({
          ..._list(
            root: false,
            rows: [
              _charge(),
              {
                'id': 'extra-current',
                'kind': 'extraordinary',
                'student_name': 'Emilia Rojas Solís',
                'month': '2026-11',
                'collection_month': '2026-11',
                'period': '2026-11',
                'amount': 11000,
                'concept': 'Ingreso parcial',
                'due_date': '2026-11-23',
                'status_name': 'Pendiente',
                'issued_at_display': '23/11/2026 15:00:00',
              },
              {
                'id': 'extra-future',
                'kind': 'extraordinary',
                'student_name': 'Emilia Rojas Solís',
                'month': '2026-12',
                'collection_month': '2026-12',
                'period': '2026-11',
                'amount': 4000,
                'concept': 'Torneo de verano',
                'due_date': '2026-12-05',
                'status_name': 'Programado',
                'issued_at_display': '23/11/2026 15:00:00',
              },
            ],
          ),
          'summary': {
            'payable_amount': 41000,
            'overdue_amount': 11000,
            'scheduled_amount': 4000,
          },
        }),
      );
      expect(find.text('Mis cobros'), findsOneWidget);
      expect(find.text('Ingreso parcial'), findsOneWidget);
      expect(find.text('Torneo de verano'), findsOneWidget);
      expect(find.text(r'$41.000 CLP'), findsOneWidget);
      expect(
        find.text(r'Programados para meses siguientes: $4.000 CLP'),
        findsOneWidget,
      );
      expect(find.text('Cobros extraordinarios'), findsNothing);
      expect(find.text('Generar mensualidad'), findsNothing);
    },
  );

  testWidgets(
    'Una denegación elimina tanto el total consolidado como los conceptos anteriores',
    (tester) async {
      var reads = 0;
      await _open(tester, (request) async {
        reads++;
        return reads == 1
            ? _json(_list(root: false, rows: [_charge()]))
            : _json({'detail': 'denied'}, 403);
      });
      expect(find.text('Total pendiente actual'), findsOneWidget);
      await _tap(tester, find.text('Actualizar'));
      expect(find.text('Total pendiente actual'), findsNothing);
      expect(find.text(r'$30.000 CLP'), findsNothing);
      expect(find.text('Emilia Rojas Solís'), findsNothing);
    },
  );
  testWidgets(
    'Una cuota proporcional anterior conserva importe e identifica su regla histórica',
    (tester) async {
      await _open(
        tester,
        (request) async => _json(
          _list(
            root: false,
            rows: [
              {
                ..._charge(amount: 11000),
                'covered_days': 11,
                'calculation_kind': 'legacy_prorated',
              },
            ],
          ),
        ),
      );
      expect(find.text(r'$11.000 CLP'), findsNWidgets(2));
      expect(
        find.textContaining('Cálculo anterior conservado'),
        findsOneWidget,
      );
    },
  );
  testWidgets(
    'Apoderada consulta cuotas sin poder emitir ni ver controles administrativos',
    (tester) async {
      await _open(tester, (request) async {
        expect(request.method, 'GET');
        return _json(_list(root: false, rows: [_charge()]));
      });
      expect(find.text('Emilia Rojas Solís'), findsOneWidget);
      expect(find.text(r'$30.000 CLP'), findsNWidgets(2));
      expect(find.text('Generar mensualidad'), findsNothing);
      expect(find.text('Vence: 27/11/2026'), findsOneWidget);
    },
  );

  testWidgets(
    'Emisión requiere confirmar y envía solo vista firmada y UUID, sin monto del cliente',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({'charge': _charge(), 'replayed': false}, 201);
        }
        return _defaults(request) ?? _json(_list());
      });
      await _start(tester);
      expect(find.text(r'$30.000 CLP'), findsOneWidget);
      expect(posted, isNull);
      await _tap(tester, find.text('Emitir mensualidad'));
      expect(posted, isNull);
      await _tap(
        tester,
        find.widgetWithText(FilledButton, 'Confirmar emisión'),
      );
      expect(posted!.keys.toSet(), {'request_id', 'preview_token'});
      expect(posted!['preview_token'], 'synthetic-signed-preview');
    },
  );

  testWidgets('Cancelar confirmación no emite una cuota', (tester) async {
    int posts = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') posts++;
      return _defaults(request) ?? _json(_list());
    });
    await _start(tester);
    await _tap(tester, find.text('Emitir mensualidad'));
    await _tap(tester, find.text('Cancelar'));
    expect(posts, 0);
    expect(find.text('Emitir mensualidad'), findsOneWidget);
  });

  testWidgets(
    'Beca cero ofrece registro sin cobro y no presenta pago electrónico',
    (tester) async {
      await _open(tester, (request) async {
        if (request.method == 'POST')
          return _json({'charge': _charge(amount: 0)}, 201);
        if (request.url.path.contains('vista-previa'))
          return _json(_preview(amount: 0));
        return _defaults(request) ?? _json(_list());
      });
      await _start(tester);
      expect(find.text('Beca completa: sin cobro.'), findsOneWidget);
      expect(find.text('Registrar sin cobro'), findsOneWidget);
      expect(find.text('Emitir mensualidad'), findsNothing);
    },
  );

  testWidgets(
    'Falta de historial impide emitir y muestra la revisión requerida',
    (tester) async {
      await _open(tester, (request) async {
        if (request.url.path.contains('vista-previa'))
          return _json({
            'can_issue': false,
            'existing': null,
            'message': 'Falta historial de grupo al inicio del período.',
          });
        return _defaults(request) ?? _json(_list());
      });
      await _start(tester);
      expect(find.textContaining('Falta historial'), findsOneWidget);
      expect(
        tester
            .widget<FilledButton>(
              find.widgetWithText(FilledButton, 'Emitir mensualidad'),
            )
            .onPressed,
        isNull,
      );
    },
  );

  testWidgets(
    'Una pérdida de respuesta conserva el mismo UUID y cuerpo al reabrir',
    (tester) async {
      final bodies = <String>[];
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          bodies.add(request.body);
          if (bodies.length == 1)
            throw http.ClientException('synthetic disconnection');
          return _json({'charge': _charge(), 'replayed': true});
        }
        return _defaults(request) ?? _json(_list());
      });
      await _start(tester);
      await _tap(tester, find.text('Emitir mensualidad'));
      await _tap(
        tester,
        find.widgetWithText(FilledButton, 'Confirmar emisión'),
      );
      await _tap(tester, find.text('Cerrar'));
      await _tap(tester, find.text('Reintentar emisión pendiente'));
      expect(
        tester
            .widget<TextFormField>(
              find.widgetWithText(TextFormField, 'Día normal de vencimiento'),
            )
            .enabled,
        isFalse,
      );
      await _tap(tester, find.text('Reintentar el mismo envío'));
      expect(bodies.length, 2);
      expect(bodies[0], bodies[1]);
    },
  );

  testWidgets(
    'Conflicto no confirma deuda y obliga a consultar antes de otro envío',
    (tester) async {
      int gets = 0;
      await _open(tester, (request) async {
        if (request.method == 'POST') return _json({'detail': 'conflict'}, 409);
        final result = _defaults(request);
        if (result != null) return result;
        gets++;
        return _json(_list());
      });
      await _start(tester);
      await _tap(tester, find.text('Emitir mensualidad'));
      await _tap(
        tester,
        find.widgetWithText(FilledButton, 'Confirmar emisión'),
      );
      expect(find.textContaining('El período ya fue emitido'), findsOneWidget);
      await _tap(tester, find.text('Cerrar y actualizar'));
      expect(gets, 2);
      expect(find.text('Reintentar emisión pendiente'), findsNothing);
    },
  );

  testWidgets(
    'Una denegación nueva borra cuotas visibles y expiración sale de la pantalla',
    (tester) async {
      int reads = 0;
      final results = await _open(tester, (request) async {
        reads++;
        return reads == 1
            ? _json(_list(rows: [_charge()]))
            : _json({'detail': 'denied'}, reads == 2 ? 403 : 401);
      });
      await _tap(tester, find.text('Actualizar'));
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      await _tap(tester, find.text('Actualizar'));
      expect(results, [true]);
      expect(find.text('Abrir mensualidades'), findsOneWidget);
    },
  );
}
