import 'dart:convert';

import 'package:club_ayuwn/payment_history_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const flowId = '00000000-0000-4000-8000-000000000001';
const bankId = '00000000-0000-4000-8000-000000000002';
Map<String, dynamic> payment({String source = 'flow'}) => {
  'id': source == 'flow' ? flowId : bankId,
  'source': source,
  'kind': 'monthly',
  'charge_id': '00000000-0000-4000-8000-000000000003',
  'student_name': 'Emilia Rojas Solís',
  'amount': 11000,
  'currency': 'CLP',
  'is_test': true,
  'status': 'paid',
  'status_name': 'Pagado en pruebas',
  'method_name': source == 'flow' ? 'Flow Sandbox' : 'Transferencia de prueba',
  'concept': 'Mensualidad ordinaria',
  'period': '2026-11',
  'collection_month': '2026-11',
  'received_on': source == 'flow' ? null : '2026-11-24',
  'registered_at_display': '24/11/2026 17:00:00',
  'registered_by_name': source == 'flow' ? 'Flow Sandbox' : 'Administración',
};
http.Response json(Map<String, dynamic> data, [int status = 200]) =>
    http.Response(
      jsonEncode(data),
      status,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );
Map<String, dynamic> listing(List<Map<String, dynamic>> rows, {String? next}) =>
    {
      'results': rows,
      'count': rows.length,
      'next': next,
      'previous': null,
      'current_month': '2026-11',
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
  tester.view.physicalSize = const Size(1100, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final exits = <bool?>[];
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            child: const Text('Abrir historial'),
            onPressed: () async {
              exits.add(
                await Navigator.of(context).push<bool>(
                  MaterialPageRoute(
                    builder: (_) => PaymentHistoryPage(
                      accessToken: 'synthetic-access',
                      clientFactory: () => MockClient((request) async {
                        expect(request.method, 'GET');
                        expect(request.followRedirects, isFalse);
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-access',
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
  await tap(tester, find.text('Abrir historial'));
  return exits;
}

void main() {
  testWidgets(
    'Detalle conserva pago original y abre consulta actualizada de devoluciones',
    (tester) async {
      final row = {
        ...payment(),
        'can_register_refund': true,
        'refund_summary': {
          'refunded_amount': 3000,
          'retained_amount': 8000,
          'refund_count': 1,
          'status_name': 'Devolución parcial registrada',
        },
      };
      final paths = <String>[];
      await open(tester, (request) async {
        paths.add(request.url.path);
        if (request.url.path == '/api/pagos/historial/') {
          return json(listing([row]));
        }
        if (request.url.path.endsWith('/devoluciones/')) {
          return json({
            'payment': row,
            'server_date': '2026-11-26',
            'results': [],
            'count': 0,
            'next': null,
          });
        }
        return json({'payment': row});
      });
      expect(find.text('Devolución parcial registrada'), findsOneWidget);
      await tap(tester, find.text('Ver detalle'));
      await tap(tester, find.text('Consultar o registrar devoluciones'));
      expect(paths.last, '/api/pagos/flow/$flowId/devoluciones/');
      expect(find.text('Pago original: \$11.000 CLP'), findsOneWidget);
      expect(find.text('Registrar devolución completada'), findsOneWidget);
    },
  );
  testWidgets(
    'Lista Flow y transferencias y reconsulta el detalle privado autorizado',
    (tester) async {
      final paths = <String>[];
      await open(tester, (request) async {
        paths.add(request.url.path);
        if (request.url.path == '/api/pagos/historial/') {
          return json(listing([payment(source: 'transfer'), payment()]));
        }
        return json({
          'payment': {
            ...payment(source: 'transfer'),
            'bank_reference': 'DEMO-TRF-001',
          },
        });
      });
      expect(find.text('Flow Sandbox'), findsOneWidget);
      expect(find.text('Transferencia de prueba'), findsOneWidget);
      await tap(tester, find.text('Ver detalle').first);
      expect(paths.last, '/api/pagos/historial/transfer/$bankId/');
      expect(find.text('Referencia bancaria: DEMO-TRF-001'), findsOneWidget);
      expect(find.text('Registrado por: Administración'), findsOneWidget);
    },
  );

  for (final status in [403, 404]) {
    testWidgets(
      'Detalle HTTP $status no reutiliza el nombre o importe de la lista',
      (tester) async {
        await open(
          tester,
          (request) async => request.url.path == '/api/pagos/historial/'
              ? json(listing([payment()]))
              : json({}, status),
        );
        await tap(tester, find.text('Ver detalle'));
        expect(find.text('Emilia Rojas Solís'), findsNothing);
        expect(find.text('\$11.000 CLP'), findsNothing);
        expect(find.textContaining('No tienes autorización'), findsOneWidget);
      },
    );
  }

  testWidgets('Fallo del servidor no se presenta como historial vacío', (
    tester,
  ) async {
    await open(tester, (_) async => json({}, 503));
    expect(
      find.text('No hay pagos registrados en esta consulta.'),
      findsNothing,
    );
    expect(
      find.textContaining('No pudimos consultar los pagos'),
      findsOneWidget,
    );
  });

  testWidgets(
    'Paginar construye otra consulta propia sin seguir el enlace devuelto',
    (tester) async {
      final hosts = <String>[];
      await open(tester, (request) async {
        hosts.add(request.url.host);
        final page = request.url.queryParameters['page'];
        return json(
          listing([
            payment(),
          ], next: page == '1' ? 'https://example.invalid/otra-api/' : null),
        );
      });
      await tap(tester, find.text('Siguiente'));
      expect(find.text('Página 2'), findsOneWidget);
      expect(hosts.length, 2);
      expect(hosts.every((host) => host == 'club-ayuwn.onrender.com'), isTrue);
    },
  );

  testWidgets('La sesión vencida en detalle se propaga y cierra el historial', (
    tester,
  ) async {
    final exits = await open(
      tester,
      (request) async => request.url.path == '/api/pagos/historial/'
          ? json(listing([payment()]))
          : json({}, 401),
    );
    await tap(tester, find.text('Ver detalle'));
    expect(exits, [true]);
    expect(find.text('Emilia Rojas Solís'), findsNothing);
  });

  testWidgets(
    'El apoderado consulta detalle de transferencia sin referencia bancaria',
    (tester) async {
      await open(
        tester,
        (request) async => request.url.path == '/api/pagos/historial/'
            ? json(listing([payment(source: 'transfer')]))
            : json({'payment': payment(source: 'transfer')}),
      );
      await tap(tester, find.text('Ver detalle'));
      expect(find.text('Medio: Transferencia de prueba'), findsOneWidget);
      expect(find.textContaining('Referencia bancaria:'), findsNothing);
      expect(find.text('Fecha de recepción: 24/11/2026'), findsOneWidget);
    },
  );

  testWidgets('Una respuesta de otro pago no se muestra como el seleccionado', (
    tester,
  ) async {
    await open(
      tester,
      (request) async => request.url.path == '/api/pagos/historial/'
          ? json(listing([payment()]))
          : json({'payment': payment(source: 'transfer')}),
    );
    await tap(tester, find.text('Ver detalle'));
    expect(find.text('Emilia Rojas Solís'), findsNothing);
    expect(
      find.textContaining('No pudimos consultar los pagos'),
      findsOneWidget,
    );
  });
}
