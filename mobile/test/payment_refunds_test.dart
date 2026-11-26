import 'dart:convert';

import 'package:club_ayuwn/payment_refunds_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const id = '00000000-0000-4000-8000-000000000001';
Map<String, dynamic> payment({bool admin = true, int refunded = 0}) => {
  'id': id,
  'source': 'flow',
  'charge_id': '00000000-0000-4000-8000-000000000002',
  'student_name': 'Martina Rojas Solís',
  'amount': 11000,
  'is_test': true,
  'can_register_refund': admin && refunded < 11000,
  'flow_order_number': admin ? 1234 : null,
  'refund_summary': {
    'refunded_amount': refunded,
    'retained_amount': 11000 - refunded,
    'refund_count': refunded == 0 ? 0 : 1,
    'status_name': refunded == 0
        ? 'Sin devoluciones registradas'
        : refunded == 11000
        ? 'Devolución total registrada'
        : 'Devolución parcial registrada',
  },
};
Map<String, dynamic> receipt(Map<String, dynamic> body) => {
  'id': '00000000-0000-4000-8000-000000000003',
  'amount': body['amount'],
  'reference': body['reference'],
  'reason': body['reason'],
  'refunded_on': body['refunded_on'],
  'currency': 'CLP',
  'verification': 'administrative',
  'recorded_by_name': 'Administración',
  'recorded_at_display': '26/11/2026 12:00:00',
  'is_test': true,
};
http.Response json(Map<String, dynamic> body, [int status = 200]) =>
    http.Response(
      jsonEncode(body),
      status,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );
Map<String, dynamic> listing({
  bool admin = true,
  int refunded = 0,
  List<Map<String, dynamic>> rows = const [],
}) => {
  'payment': payment(admin: admin, refunded: refunded),
  'server_date': '2026-11-26',
  'results': rows,
  'count': rows.length,
  'next': null,
};

Future<void> tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder.hitTestable());
  await tester.pumpAndSettle();
}

Future<List<bool?>> open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  tester.view.physicalSize = const Size(1100, 2100);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final exits = <bool?>[];
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            child: const Text('Abrir'),
            onPressed: () async {
              exits.add(
                await Navigator.of(context).push<bool>(
                  MaterialPageRoute(
                    builder: (_) => PaymentRefundsPage(
                      accessToken: 'synthetic',
                      payment: payment(),
                      clientFactory: () => MockClient((request) {
                        expect(request.followRedirects, isFalse);
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic',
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
  await tap(tester, find.text('Abrir'));
  return exits;
}

Future<void> form(WidgetTester tester, {String amount = '3000'}) async {
  await tap(tester, find.text('Registrar devolución completada'));
  await tester.enterText(
    find.widgetWithText(TextFormField, 'Monto devuelto en CLP'),
    amount,
  );
  await tester.enterText(
    find.widgetWithText(TextFormField, 'Número de reembolso Flow'),
    '5678',
  );
  await tester.enterText(
    find.widgetWithText(TextFormField, 'Motivo de la devolución'),
    'Importe autorizado devuelto.',
  );
  await tap(tester, find.byType(CheckboxListTile));
}

void main() {
  testWidgets(
    'Un recibo de otro pago no se presenta como devolución registrada',
    (tester) async {
      await open(tester, (request) async {
        if (request.method == 'GET') return json(listing());
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        return json({
          'order_id': '00000000-0000-4000-8000-000000000099',
          'refund': receipt(body),
        }, 201);
      });
      await form(tester);
      await tap(tester, find.text('Registrar devolución'));
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(
        find.textContaining('No pudimos confirmar el registro'),
        findsOneWidget,
      );
    },
  );
  testWidgets('Registra parcial y muestra total devuelto sin reabrir deuda', (
    tester,
  ) async {
    final posted = <Map<String, dynamic>>[];
    await open(tester, (request) async {
      if (request.method == 'GET') {
        return json(
          listing(
            refunded: posted.isEmpty ? 0 : 3000,
            rows: posted.isEmpty ? [] : [receipt(posted.first)],
          ),
        );
      }
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      posted.add(body);
      expect(request.url.path, '/api/pagos/flow/$id/devoluciones/');
      return json({'order_id': id, 'refund': receipt(body)}, 201);
    });
    await form(tester);
    await tap(tester, find.text('Registrar devolución'));
    expect(posted.single['amount'], 3000);
    expect(posted.single['expected_refunded_amount'], 0);
    expect(posted.single['verified_completed'], isTrue);
    expect(posted.single['refunded_on'], '2026-11-26');
    expect(find.text('Devolución parcial registrada'), findsOneWidget);
    expect(find.text('Importe restante del pago: \$8.000 CLP'), findsOneWidget);
    expect(find.text('Número de reembolso Flow: 5678'), findsOneWidget);
  });

  testWidgets(
    'Apoderado consulta devoluciones sin acciones ni referencias administrativas',
    (tester) async {
      final row = receipt({'amount': 11000, 'refunded_on': '2026-11-26'})
        ..remove('reference')
        ..remove('reason');
      await open(
        tester,
        (_) async => json(listing(admin: false, refunded: 11000, rows: [row])),
      );
      expect(find.text('Registrar devolución completada'), findsNothing);
      expect(find.text('Devolución total registrada'), findsOneWidget);
      expect(find.text('Importe restante del pago: \$0 CLP'), findsOneWidget);
      expect(find.textContaining('Número de reembolso Flow:'), findsNothing);
    },
  );

  testWidgets(
    'No envía un monto superior al disponible ni una confirmación omitida',
    (tester) async {
      var posts = 0;
      await open(tester, (request) async {
        if (request.method == 'POST') posts++;
        return json(listing());
      });
      await form(tester, amount: '12000');
      await tap(tester, find.text('Registrar devolución'));
      expect(posts, 0);
      expect(find.textContaining('saldo disponible'), findsOneWidget);
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Monto devuelto en CLP'),
        '3000',
      );
      await tap(tester, find.byType(CheckboxListTile));
      await tap(tester, find.text('Registrar devolución'));
      expect(posts, 0);
      expect(find.textContaining('Comprueba primero en Flow'), findsOneWidget);
    },
  );

  testWidgets('Cancelar no registra ninguna devolución', (tester) async {
    var posts = 0;
    await open(tester, (request) async {
      if (request.method == 'POST') posts++;
      return json(listing());
    });
    await form(tester);
    await tap(tester, find.text('Cancelar'));
    expect(posts, 0);
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets(
    'Respuesta incierta conserva identificador al cerrar y reintentar',
    (tester) async {
      final bodies = <Map<String, dynamic>>[];
      await open(tester, (request) async {
        if (request.method == 'GET') return json(listing());
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        bodies.add(body);
        if (bodies.length == 1) throw const FormatException('lost connection');
        return json({'order_id': id, 'refund': receipt(body)}, 200);
      });
      await form(tester);
      await tap(tester, find.text('Registrar devolución'));
      expect(
        find.textContaining('No pudimos confirmar el registro'),
        findsOneWidget,
      );
      await tap(tester, find.text('Cerrar y conservar solicitud'));
      await tap(tester, find.text('Reintentar el mismo registro'));
      await tap(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(
            FilledButton,
            'Reintentar el mismo registro',
          ),
        ),
      );
      expect(bodies.length, 2);
      expect(bodies[0], bodies[1]);
    },
  );

  testWidgets(
    'Conflicto no muestra éxito ni permite sobrescribir otro registro',
    (tester) async {
      await open(
        tester,
        (request) async =>
            request.method == 'GET' ? json(listing()) : json({}, 409),
      );
      await form(tester);
      await tap(tester, find.text('Registrar devolución'));
      expect(find.textContaining('El registro cambió'), findsOneWidget);
      expect(
        find
            .widgetWithText(FilledButton, 'Registrar devolución')
            .evaluate()
            .single
            .widget,
        isA<FilledButton>().having(
          (button) => button.onPressed,
          'disabled',
          isNull,
        ),
      );
    },
  );

  testWidgets('Sesión vencida en registro vuelve atrás sin conservar campos', (
    tester,
  ) async {
    final exits = await open(
      tester,
      (request) async =>
          request.method == 'GET' ? json(listing()) : json({}, 401),
    );
    await form(tester);
    await tap(tester, find.text('Registrar devolución'));
    expect(exits, [true]);
    expect(find.text('5678'), findsNothing);
  });

  testWidgets('Una denegación de lectura no muestra detalles guardados', (
    tester,
  ) async {
    await open(tester, (_) async => json({}, 403));
    expect(find.text('Martina Rojas Solís'), findsNothing);
    expect(find.textContaining('No tienes autorización'), findsOneWidget);
  });
}
