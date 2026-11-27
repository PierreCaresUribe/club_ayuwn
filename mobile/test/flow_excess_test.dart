import 'dart:convert';

import 'package:club_ayuwn/flow_excess_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const id = '00000000-0000-4000-8000-000000000099';
Map<String, dynamic> data({
  int refunded = 0,
  List<Object> reviews = const [],
  List<Object> refunds = const [],
}) => {
  'id': id,
  'amount': 30000,
  'currency': 'CLP',
  'student_name': 'Emilia Rojas Solís',
  'concept': 'Mensualidad ordinaria',
  'environment': 'sandbox',
  'is_test': true,
  'flow_order_number': '98765',
  'confirmed_on': '2026-11-27',
  'server_date': '2026-11-27',
  'summary': {
    'refunded_amount': refunded,
    'remaining_amount': 30000 - refunded,
    'closed': refunded == 30000,
    'status_name': refunded == 30000
        ? 'Resuelto · devolución total registrada'
        : 'Pendiente de conciliación',
  },
  'reviews': {
    'results': reviews,
    'page': 1,
    'count': reviews.length,
    'has_next': false,
  },
  'refunds': {
    'results': refunds,
    'page': 1,
    'count': refunds.length,
    'has_next': false,
  },
};
http.Response json(Object value, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(value)),
  status,
  headers: {'content-type': 'application/json'},
);
Future<void> tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: FlowExcessPage(
        accessToken: 'synthetic-excess-token',
        orderId: id,
        clientFactory: () => MockClient((request) async {
          expect(
            request.headers['Authorization'],
            'Bearer synthetic-excess-token',
          );
          expect(request.followRedirects, isFalse);
          expect(request.url.host, 'club-ayuwn.onrender.com');
          return handler(request);
        }),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> refundForm(WidgetTester tester, [String amount = '10000']) async {
  await tap(tester, find.text('Registrar devolución verificada'));
  await tester.enterText(
    find.byKey(const ValueKey('excess-refund-amount')),
    amount,
  );
  await tester.enterText(
    find.byKey(const ValueKey('excess-refund-reference')),
    '123456',
  );
  await tester.enterText(
    find.byKey(const ValueKey('excess-case-note')),
    'Devolución completada y contrastada en Flow.',
  );
  await tap(tester, find.byType(CheckboxListTile));
}

void main() {
  testWidgets(
    'Seguimiento queda visible y no se presenta como devolución ni cierre',
    (tester) async {
      Map<String, dynamic>? sent;
      final reviews = <Object>[];
      await open(tester, (request) async {
        if (request.method == 'GET') return json(data(reviews: reviews));
        expect(request.url.path.endsWith('/revisiones/'), isTrue);
        sent = jsonDecode(request.body);
        final review = {
          'id': 1,
          'note': sent!['note'],
          'recorded_at_display': '27/11/2026 20:00',
          'actor_name': 'Administración',
        };
        reviews.add(review);
        return json({'id': id, 'review': review, 'replayed': false}, 201);
      });
      await tap(tester, find.text('Registrar seguimiento'));
      await tester.enterText(
        find.byKey(const ValueKey('excess-case-note')),
        'Contacto interno; devolución pendiente de verificar.',
      );
      await tap(tester, find.text('Guardar registro'));
      expect(sent!['request_id'], isA<String>());
      expect(sent, isNot(contains('actor_id')));
      expect(
        find.text('Contacto interno; devolución pendiente de verificar.'),
        findsOneWidget,
      );
      expect(find.text('Registrar devolución verificada'), findsOneWidget);
    },
  );

  for (final amount in [10000, 30000]) {
    testWidgets(
      'Devolución $amount actualiza saldo y solo cierra si es total',
      (tester) async {
        var total = 0;
        Map<String, dynamic>? sent;
        await open(tester, (request) async {
          if (request.method == 'GET') return json(data(refunded: total));
          sent = jsonDecode(request.body);
          total = sent!['amount'];
          return json({
            'id': id,
            'refund': {'amount': total, 'reference': sent!['reference']},
            'replayed': false,
          }, 201);
        });
        await refundForm(tester, '$amount');
        await tap(tester, find.text('Guardar registro'));
        expect(sent!['expected_refunded_amount'], 0);
        expect(sent!['verified_completed'], isTrue);
        expect(sent, isNot(contains('environment')));
        expect(
          find.text('Registrar devolución verificada'),
          amount == 30000 ? findsNothing : findsOneWidget,
        );
        if (amount == 30000)
          expect(
            find.text('Resuelto · devolución total registrada'),
            findsOneWidget,
          );
      },
    );
  }

  testWidgets(
    'Pérdida de respuesta conserva el mismo cuerpo y UUID al reintentar',
    (tester) async {
      final sent = <Map<String, dynamic>>[];
      var refunded = 0;
      await open(tester, (request) async {
        if (request.method == 'GET') return json(data(refunded: refunded));
        sent.add(jsonDecode(request.body));
        if (sent.length == 1) throw http.ClientException('synthetic offline');
        refunded = 10000;
        return json({
          'id': id,
          'refund': {'amount': 10000, 'reference': '123456'},
          'replayed': true,
        });
      });
      await refundForm(tester);
      await tap(tester, find.text('Guardar registro'));
      expect(
        tester
            .widget<TextFormField>(
              find.byKey(const ValueKey('excess-refund-amount')),
            )
            .enabled,
        isFalse,
      );
      await tap(tester, find.text('Reintentar el mismo envío'));
      expect(sent, hasLength(2));
      expect(sent[1], sent[0]);
    },
  );

  testWidgets('Una denegación nueva elimina datos del caso y su historial', (
    tester,
  ) async {
    var denied = false;
    await open(
      tester,
      (request) async => denied
          ? http.Response('Denied', 403)
          : json(
              data(
                reviews: [
                  {'note': 'Gestión privada', 'recorded_at_display': 'Hoy'},
                ],
              ),
            ),
    );
    expect(find.text('Gestión privada'), findsOneWidget);
    denied = true;
    await tap(tester, find.text('Actualizar caso'));
    expect(find.text('Gestión privada'), findsNothing);
    expect(find.text('Emilia Rojas Solís'), findsNothing);
    expect(
      find.text('No tienes permiso para consultar este caso.'),
      findsOneWidget,
    );
  });

  testWidgets(
    'Un conflicto obliga a recargar y no conserva el formulario como exitoso',
    (tester) async {
      var changed = false;
      var writes = 0;
      await open(tester, (request) async {
        if (request.method == 'GET')
          return json(data(refunded: changed ? 10000 : 0));
        writes++;
        changed = true;
        return json({
          'detail': 'Las devoluciones cambiaron. Actualiza antes de continuar.',
        }, 409);
      });
      await refundForm(tester);
      await tap(tester, find.text('Guardar registro'));
      expect(find.text('Actualiza el caso'), findsOneWidget);
      await tap(tester, find.text('Entendido'));
      expect(writes, 1);
      expect(
        find.byKey(const ValueKey('excess-refund-reference')),
        findsNothing,
      );
      expect(
        find.textContaining('Devoluciones registradas: \$10.000'),
        findsOneWidget,
      );
    },
  );

  testWidgets('Sin confirmación o con monto excesivo no envía una devolución', (
    tester,
  ) async {
    var writes = 0;
    await open(tester, (request) async {
      if (request.method == 'POST') writes++;
      return json(data());
    });
    await refundForm(tester, '30001');
    await tap(tester, find.text('Guardar registro'));
    expect(writes, 0);
    await tester.enterText(
      find.byKey(const ValueKey('excess-refund-amount')),
      '10000',
    );
    await tap(tester, find.byType(CheckboxListTile));
    await tap(tester, find.text('Guardar registro'));
    expect(writes, 0);
  });
}
