import 'dart:async';
import 'dart:convert';

import 'package:club_ayuwn/extraordinary_charges_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> _row({
  String concept = 'Ingreso parcial de noviembre',
  String timing = 'immediate',
}) => {
  'id': '00000000-0000-4000-8000-000000000001',
  'student_name': 'Martina Rojas Solís',
  'student_id': 1,
  'concept': concept,
  'purpose': 'entry',
  'period': '2026-11',
  'amount': 12000,
  'collection_month': timing == 'immediate' ? '2026-11' : '2026-12',
  'timing': timing,
  'due_date': timing == 'immediate' ? '2026-11-23' : '2026-12-05',
  'status_name': timing == 'immediate' ? 'Pendiente' : 'Programado',
  'issued_at_display': '23/11/2026 15:00:00',
  'reason': null,
};
Map<String, dynamic> _list({
  bool create = true,
  List<Map<String, dynamic>> rows = const [],
}) => {
  'results': rows,
  'can_create': create,
  'current_month': '2026-11',
  'next_collection_month': '2026-12',
  'next_due_date': '2026-12-05',
  'next': null,
  'count': rows.length,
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
  tester.view.physicalSize = const Size(1000, 2200);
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
              results.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => ExtraordinaryChargesPage(
                      accessToken: 'synthetic-extra-token',
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-extra-token',
                        );
                        if (request.url.path.contains('opciones'))
                          return _json({
                            'results': [
                              {'id': 1, 'name': 'Martina Rojas Solís'},
                            ],
                            'next': null,
                          });
                        return handler(request);
                      }),
                    ),
                  ),
                ),
              );
            },
            child: const Text('Abrir extraordinarios'),
          ),
        ),
      ),
    ),
  );
  await _tap(tester, find.text('Abrir extraordinarios'));
  return results;
}

Future<void> _form(WidgetTester tester, {bool entry = true}) async {
  await _tap(tester, find.text('Registrar cobro extraordinario'));
  await _tap(tester, find.text('Martina Rojas Solís').last);
  if (entry)
    await _tap(tester, find.text('Corresponde a ingreso a mitad de mes'));
  await tester.enterText(
    find.widgetWithText(TextFormField, 'Concepto'),
    'Ingreso parcial de noviembre',
  );
  await tester.enterText(
    find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
    '12000',
  );
  await tester.enterText(
    find.widgetWithText(TextFormField, 'Motivo y autorización'),
    'Monto autorizado para demostración',
  );
}

Future<void> _confirm(WidgetTester tester) async {
  await _tap(tester, find.text('Registrar cobro'));
  await _tap(tester, find.widgetWithText(FilledButton, 'Confirmar registro'));
}

void main() {
  testWidgets(
    'La casilla activa la orientación y al desmarcar conserva el monto manual',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({
            'charge': {..._row(), 'purpose': 'other'},
          }, 201);
        }
        return _json(_list());
      });
      await _form(tester, entry: false);
      expect(find.text('Ver monto orientativo'), findsNothing);
      await _tap(tester, find.text('Corresponde a ingreso a mitad de mes'));
      expect(find.text('Ver monto orientativo'), findsOneWidget);
      await _tap(tester, find.text('Corresponde a ingreso a mitad de mes'));
      expect(find.text('Ver monto orientativo'), findsNothing);
      expect(
        tester
            .widget<TextFormField>(
              find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
            )
            .controller!
            .text,
        '12000',
      );
      await _confirm(tester);
      expect(posted!['purpose'], 'other');
      expect(posted!['amount'], 12000);
    },
  );

  testWidgets(
    'Otro concepto autorizado de 351 se registra para Flow real solo tras confirmar',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        expect(request.url.path.contains('orden-flow'), isFalse);
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({
            'charge': {..._row(), 'amount': 351, 'purpose': 'demo'},
          }, 201);
        }
        return _json({..._list(), 'real_demo_available': true});
      });
      await _form(tester, entry: false);
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
        '351',
      );
      await tester.pump();
      expect(posted, isNull);
      await _tap(tester, find.text('Registrar cobro'));
      expect(
        find.textContaining('Registrar el cobro no realiza el pago.'),
        findsOneWidget,
      );
      expect(posted, isNull);
      await _tap(
        tester,
        find.widgetWithText(FilledButton, 'Confirmar registro'),
      );
      expect(posted!['purpose'], 'demo');
      expect(posted!['amount'], 351);
      expect(posted!['timing'], 'immediate');
      expect(posted!.containsKey('environment'), isFalse);
    },
  );

  testWidgets('No hay una categoría adicional de verificación de pago', (
    tester,
  ) async {
    await _open(tester, (_) async => _json(_list()));
    await _form(tester, entry: false);
    expect(find.text('Tipo de concepto'), findsNothing);
    expect(find.text('Otro concepto autorizado'), findsNothing);
    expect(
      tester.widget<CheckboxListTile>(find.byType(CheckboxListTile)).value,
      isFalse,
    );
  });

  testWidgets('Cancelar el registro de demostración no crea deuda', (
    tester,
  ) async {
    var posts = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') posts++;
      return _json({..._list(), 'real_demo_available': true});
    });
    await _form(tester, entry: false);
    await tester.enterText(
      find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
      '351',
    );
    await tester.pump();
    await _tap(tester, find.text('Registrar cobro'));
    await _tap(tester, find.widgetWithText(TextButton, 'Cancelar'));
    expect(posts, 0);
    expect(find.text('Nuevo cobro extraordinario'), findsOneWidget);
  });
  testWidgets('Sin habilitación real otro concepto de 351 conserva Sandbox', (
    tester,
  ) async {
    Map<String, dynamic>? posted;
    await _open(tester, (request) async {
      if (request.method == 'POST') {
        posted = jsonDecode(request.body);
        return _json({
          'charge': {..._row(), 'amount': 351, 'purpose': 'other'},
        }, 201);
      }
      return _json(_list());
    });
    await _form(tester, entry: false);
    await tester.enterText(
      find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
      '351',
    );
    await tester.pump();
    await _confirm(tester);
    expect(posted!['purpose'], 'other');
  });

  testWidgets(
    'Un cobro extraordinario pendiente no ofrece transferencias manuales',
    (tester) async {
      await _open(
        tester,
        (_) async => _json(
          _list(
            rows: [
              {..._row(), 'payable': true},
            ],
          ),
        ),
      );
      expect(find.text('Registrar transferencia'), findsNothing);
      expect(find.text('Ver transferencia histórica'), findsNothing);
    },
  );

  testWidgets(
    'El cobro extraordinario conserva el recibo histórico de solo lectura',
    (tester) async {
      const identifier = '00000000-0000-4000-8000-000000000002';
      final methods = <String>[];
      await _open(tester, (request) async {
        methods.add(request.method);
        if (request.url.path == '/api/pagos/transferencias/$identifier/') {
          return _json({
            'transfer': {
              'id': identifier,
              'charge_id': _row()['id'],
              'kind': 'extraordinary',
              'amount': 12000,
              'currency': 'CLP',
              'method': 'bank_transfer',
              'is_test': true,
              'reference': 'DEMO-EXTRA-HISTORICA',
              'received_on': '2026-11-24',
              'verified_at_display': '24/11/2026 16:00:00',
            },
          });
        }
        return _json(
          _list(
            rows: [
              {..._row(), 'transfer_id': identifier, 'payable': false},
            ],
          ),
        );
      });
      await _tap(tester, find.text('Ver transferencia histórica'));
      expect(find.text('Referencia: DEMO-EXTRA-HISTORICA'), findsOneWidget);
      expect(methods.every((method) => method == 'GET'), isTrue);
      expect(find.byType(TextFormField), findsNothing);
    },
  );

  testWidgets(
    'Sugerencia no sobrescribe lo escrito y usarla permite editar libremente el importe final',
    (tester) async {
      final suggestion = Completer<http.Response>();
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.url.path.contains('sugerencia')) return suggestion.future;
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({
            'charge': {..._row(), 'amount': posted!['amount']},
          }, 201);
        }
        return _json(_list());
      });
      await _form(tester);
      await tester.ensureVisible(find.text('Ver monto orientativo'));
      await tester.tap(find.text('Ver monto orientativo'));
      await tester.pump();
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
        '13000',
      );
      suggestion.complete(
        _json({
          'amount': 15000,
          'base_amount': 30000,
          'covered_days': 15,
          'days_in_month': 30,
          'is_binding': false,
          'message': 'Referencia opcional.',
        }),
      );
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<TextFormField>(
              find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
            )
            .controller!
            .text,
        '13000',
      );
      await _tap(tester, find.text('Usar monto sugerido'));
      expect(
        tester
            .widget<TextFormField>(
              find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
            )
            .controller!
            .text,
        '15000',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
        '14000',
      );
      await _confirm(tester);
      expect(posted!['amount'], 14000);
      expect(posted!.containsKey('suggested_amount'), isFalse);
    },
  );

  testWidgets(
    'Sugerencia no disponible permite registrar el monto manual autorizado',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.url.path.contains('sugerencia'))
          return _json({
            'amount': null,
            'is_binding': false,
            'message': 'No hay datos suficientes para recomendar un importe.',
          });
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({'charge': _row()}, 201);
        }
        return _json(_list());
      });
      await _form(tester);
      await _tap(tester, find.text('Ver monto orientativo'));
      expect(find.text('Usar monto sugerido'), findsNothing);
      await _confirm(tester);
      expect(posted!['amount'], 12000);
    },
  );
  testWidgets(
    'Registro inmediato envía monto manual sin cálculo proporcional y requiere confirmación',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({'charge': _row()}, 201);
        }
        return _json(_list());
      });
      await _form(tester);
      await _tap(tester, find.text('Registrar cobro'));
      expect(posted, isNull);
      await _tap(
        tester,
        find.widgetWithText(FilledButton, 'Confirmar registro'),
      );
      expect(posted!['amount'], 12000);
      expect(posted!['period'], '2026-11');
      expect(posted!['timing'], 'immediate');
      expect(posted!['expected_collection_month'], '2026-11');
      expect(posted!.containsKey('covered_days'), isFalse);
    },
  );

  testWidgets(
    'Mes siguiente conserva período original y fija contexto del mes de cobro',
    (tester) async {
      Map<String, dynamic>? posted;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          posted = jsonDecode(request.body);
          return _json({'charge': _row(timing: 'next_month')}, 201);
        }
        return _json(_list());
      });
      await _form(tester);
      await _tap(tester, find.byType(DropdownButtonFormField<String>).first);
      await _tap(tester, find.text('Mes siguiente: Diciembre de 2026').last);
      await _confirm(tester);
      expect(posted!['timing'], 'next_month');
      expect(posted!['expected_collection_month'], '2026-12');
      expect(posted!['period'], '2026-11');
    },
  );

  testWidgets(
    'Apoderada consulta conceptos separados sin crear ni ver motivo privado',
    (tester) async {
      await _open(
        tester,
        (request) async => _json(
          _list(
            create: false,
            rows: [
              _row(),
              {
                ..._row(concept: 'Torneo de verano'),
                'id': 'other-id',
                'amount': 5000,
              },
            ],
          ),
        ),
      );
      expect(find.text('Registrar cobro extraordinario'), findsNothing);
      expect(find.text('Ingreso parcial de noviembre'), findsOneWidget);
      expect(find.text('Torneo de verano'), findsOneWidget);
      expect(find.text(r'$12.000 CLP'), findsOneWidget);
      expect(find.text(r'$5.000 CLP'), findsOneWidget);
      expect(find.textContaining('Motivo:'), findsNothing);
    },
  );

  testWidgets('Cancelar confirmación no registra un cobro', (tester) async {
    int posts = 0;
    await _open(tester, (request) async {
      if (request.method == 'POST') posts++;
      return _json(_list());
    });
    await _form(tester);
    await _tap(tester, find.text('Registrar cobro'));
    await _tap(tester, find.text('Cancelar'));
    expect(posts, 0);
  });

  testWidgets(
    'Resultado incierto conserva monto y UUID al cerrar y reabrir el formulario',
    (tester) async {
      final bodies = <String>[];
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          bodies.add(request.body);
          if (bodies.length == 1)
            throw http.ClientException('synthetic offline');
          return _json({'charge': _row(), 'replayed': true});
        }
        return _json(_list());
      });
      await _form(tester);
      await _confirm(tester);
      await _tap(tester, find.text('Cerrar'));
      await _tap(tester, find.text('Reintentar registro pendiente'));
      expect(
        tester
            .widget<TextFormField>(
              find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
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
    'Concepto duplicado exige actualizar sin presentarlo como registrado',
    (tester) async {
      int reads = 0;
      await _open(tester, (request) async {
        if (request.method == 'POST') return _json({'detail': 'conflict'}, 409);
        reads++;
        return _json(_list());
      });
      await _form(tester);
      await _confirm(tester);
      expect(find.textContaining('El concepto ya existe'), findsOneWidget);
      await _tap(tester, find.text('Cerrar y actualizar'));
      expect(reads, 2);
      expect(find.text('Reintentar registro pendiente'), findsNothing);
    },
  );

  testWidgets('Denegación retira datos y expiración vuelve al inicio', (
    tester,
  ) async {
    int reads = 0;
    final results = await _open(tester, (request) async {
      reads++;
      return reads == 1
          ? _json(_list(rows: [_row()]))
          : _json({'detail': 'denied'}, reads == 2 ? 403 : 401);
    });
    await _tap(tester, find.text('Actualizar'));
    expect(find.text('Martina Rojas Solís'), findsNothing);
    await _tap(tester, find.text('Actualizar'));
    expect(results, [true]);
  });

  testWidgets(
    'Monto cero se rechaza y no se calcula ni sustituye automáticamente',
    (tester) async {
      int posts = 0;
      await _open(tester, (request) async {
        if (request.method == 'POST') posts++;
        return _json(_list());
      });
      await _form(tester);
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto autorizado en CLP'),
        '0',
      );
      await _tap(tester, find.text('Registrar cobro'));
      expect(posts, 0);
      expect(
        find.text('Ingresa un monto entero mayor que cero.'),
        findsOneWidget,
      );
    },
  );
}
