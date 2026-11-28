import 'dart:convert';

import 'package:club_ayuwn/flow_review_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const orderId = '00000000-0000-4000-8000-000000000001';
Map<String, dynamic> order({String state = 'pending'}) => {
  'id': orderId,
  'amount': 11000,
  'currency': 'CLP',
  'environment': 'sandbox',
  'is_test': true,
  'state': state,
  'state_name': state == 'paid' ? 'Pagado en pruebas' : 'Pendiente de pago',
  'checkout_url': null,
  'student_name': 'Martina Rojas Solís',
  'concept': 'Cobro parcial',
  'requested_by_name': 'Camila Solís Leiva',
  'created_at_display': '24/11/2026 15:00:00',
  'expires_at_display': '24/11/2026 15:30:00',
};
Map<String, dynamic> detail({String state = 'pending'}) => {
  'order': order(state: state),
  'history': [
    {'action': 'created', 'code': '', 'at': '24/11/2026 15:00:00'},
  ],
};
http.Response json(Map<String, dynamic> data, [int code = 200]) =>
    http.Response(
      jsonEncode(data),
      code,
      headers: {'content-type': 'application/json; charset=utf-8'},
    );
Map<String, dynamic> listing(List<Map<String, dynamic>> rows) => {
  'count': rows.length,
  'next': null,
  'results': rows,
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
            child: const Text('Abrir revisión'),
            onPressed: () async {
              exits.add(
                await Navigator.of(context).push<bool>(
                  MaterialPageRoute(
                    builder: (_) => FlowReviewPage(
                      accessToken: 'synthetic-access',
                      clientFactory: () => MockClient((request) async {
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(request.followRedirects, isFalse);
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-access',
                        );
                        if (request.method == 'POST') {
                          expect(
                            request.url.path,
                            '/api/pagos/flow/ordenes/$orderId/consultar/',
                          );
                          expect(jsonDecode(request.body), isEmpty);
                        }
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
  await tap(tester, find.text('Abrir revisión'));
  return exits;
}

void main() {
  testWidgets('Ofrece resultados de Flow y una sola bandeja de revisión', (
    tester,
  ) async {
    await open(tester, (_) async => json(listing([])));
    await tap(tester, find.byType(DropdownButtonFormField<String>));
    for (final label in [
      'Por revisar',
      'Todos',
      'Pendientes',
      'Pagados',
      'Rechazados',
      'Anulados',
    ]) {
      expect(find.text(label), findsWidgets);
    }
    for (final label in ['Sin confirmar', 'Requieren revisión', 'Excedentes']) {
      expect(find.text(label), findsNothing);
    }
  });

  for (final state in ['creating', 'unknown', 'review', 'excess']) {
    testWidgets(
      'Mantiene visible y revalida la incidencia $state sin conciliar',
      (tester) async {
        final calls = <String>[];
        await open(tester, (request) async {
          calls.add(request.url.path);
          return json(
            request.url.path.endsWith('/ordenes/')
                ? listing([order(state: state)])
                : detail(state: state),
          );
        });
        await tap(tester, find.text('Revisar intento'));
        expect(find.text('Comprobar estado'), findsOneWidget);
        expect(find.text('Conciliar excedente'), findsNothing);
        expect(find.text('Registrar devolución verificada'), findsNothing);
        expect(find.text('Nuevo intento'), findsNothing);
        expect(calls, [
          '/api/pagos/flow/ordenes/',
          '/api/pagos/flow/ordenes/$orderId/',
        ]);
        if (state == 'excess') {
          expect(
            find.text('Pago confirmado pendiente de revisión'),
            findsOneWidget,
          );
          expect(
            find.textContaining('no se aplicó otro abono'),
            findsOneWidget,
          );
        }
      },
    );
  }

  testWidgets(
    'Carga por revisar y revalida el detalle sin crear o comprobar otra orden',
    (tester) async {
      final methods = <String>[];
      await open(tester, (request) async {
        methods.add(request.method);
        if (request.url.path.endsWith('/ordenes/')) {
          expect(request.url.queryParameters['state'], 'attention');
          return json(listing([order()]));
        }
        return json(detail());
      });
      await tap(tester, find.text('Revisar intento'));
      expect(find.text('Apoderado: Camila Solís Leiva'), findsOneWidget);
      expect(find.text('Orden creada'), findsOneWidget);
      expect(methods, ['GET', 'GET']);
    },
  );

  testWidgets(
    'El filtro Todos permite consultar también los intentos terminados',
    (tester) async {
      final filters = <String?>[];
      await open(tester, (request) async {
        final state = request.url.queryParameters['state'];
        filters.add(state);
        return json(listing(state == 'all' ? [order(state: 'paid')] : []));
      });
      expect(find.text('No hay intentos en esta consulta.'), findsOneWidget);
      await tap(tester, find.byType(DropdownButtonFormField<String>));
      await tap(tester, find.text('Todos').last);
      expect(filters, ['attention', 'all']);
      expect(find.text('Pagado en pruebas'), findsOneWidget);
    },
  );

  testWidgets(
    'Una reconsulta incierta no se presenta como exitosa ni permite otro pago',
    (tester) async {
      var posts = 0;
      await open(tester, (request) async {
        if (request.method == 'POST') {
          posts++;
          return json({'verification_confirmed': false, 'order': order()}, 202);
        }
        return json(
          request.url.path.endsWith('/ordenes/')
              ? listing([order()])
              : detail(),
        );
      });
      await tap(tester, find.text('Revisar intento'));
      await tap(tester, find.text('Comprobar estado'));
      expect(posts, 1);
      expect(
        find.textContaining('El intento se conserva para revisión'),
        findsOneWidget,
      );
      expect(find.text('Consulta completada.'), findsNothing);
      expect(find.text('Nuevo intento'), findsNothing);
    },
  );

  testWidgets(
    'Un resultado verificado se muestra tras consultar de nuevo el detalle',
    (tester) async {
      var paid = false;
      await open(tester, (request) async {
        if (request.method == 'POST') {
          paid = true;
          return json({
            'verification_confirmed': true,
            'order': order(state: 'paid'),
          });
        }
        return json(
          request.url.path.endsWith('/ordenes/')
              ? listing([order()])
              : detail(state: paid ? 'paid' : 'pending'),
        );
      });
      await tap(tester, find.text('Revisar intento'));
      await tap(tester, find.text('Comprobar estado'));
      expect(find.text('Consulta completada.'), findsOneWidget);
      expect(find.text('Pagado en pruebas'), findsOneWidget);
      expect(find.text('Devolver'), findsNothing);
      expect(find.text('Pagar'), findsNothing);
    },
  );

  testWidgets('Una denegación nueva no muestra la ficha guardada de la lista', (
    tester,
  ) async {
    await open(
      tester,
      (request) async => request.url.path.endsWith('/ordenes/')
          ? json(listing([order()]))
          : json({}, 403),
    );
    await tap(tester, find.text('Revisar intento'));
    expect(find.text('Martina Rojas Solís'), findsNothing);
    expect(find.textContaining('No tienes autorización'), findsOneWidget);
  });

  testWidgets('Sesión vencida en detalle cierra el panel y se propaga', (
    tester,
  ) async {
    final exits = await open(
      tester,
      (request) async => request.url.path.endsWith('/ordenes/')
          ? json(listing([order()]))
          : json({}, 401),
    );
    await tap(tester, find.text('Revisar intento'));
    expect(exits, [true]);
  });

  testWidgets(
    'Un fallo del servidor no se presenta como ausencia de intentos',
    (tester) async {
      await open(tester, (_) async => json({}, 503));
      expect(find.text('No hay intentos en esta consulta.'), findsNothing);
      expect(
        find.textContaining('No pudimos confirmar la consulta'),
        findsOneWidget,
      );
    },
  );
}
