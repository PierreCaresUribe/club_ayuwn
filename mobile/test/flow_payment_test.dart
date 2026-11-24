import 'dart:async';
import 'dart:convert';

import 'package:club_ayuwn/flow_payment_page.dart';
import 'package:club_ayuwn/monthly_charges_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const chargeId = '00000000-0000-4000-8000-000000000001';
const orderId = '00000000-0000-4000-8000-000000000002';
const checkout =
    'https://sandbox.flow.cl/app/web/pay.php?token=synthetic_flow_token_0123456789';
Map<String, dynamic> charge({bool payable = true}) => {
  'id': chargeId,
  'kind': 'monthly',
  'student_id': 1,
  'student_name': 'Martina Rojas Solís',
  'concept': 'Mensualidad ordinaria',
  'month': '2026-11',
  'amount': 30000,
  'base_amount': 30000,
  'covered_days': 30,
  'days_in_month': 30,
  'due_date': '2026-11-30',
  'status_name': 'Pendiente',
  'issued_at_display': '24/11/2026 12:00:00',
  'status': 'pending',
  'can_pay_online': payable,
  'payable': payable,
};
Map<String, dynamic> order({
  String state = 'pending',
  String? url = checkout,
}) => {
  'id': orderId,
  'kind': 'monthly',
  'charge_id': chargeId,
  'amount': 30000,
  'currency': 'CLP',
  'environment': 'sandbox',
  'is_test': true,
  'state': state,
  'state_name': {
    'pending': 'Pendiente de pago',
    'paid': 'Pagado en pruebas',
    'unknown': 'Creación por confirmar',
    'review': 'Requiere revisión',
    'cancelled': 'Anulado por Flow',
    'rejected': 'Rechazado por Flow',
    'excess': 'Pago excedente',
  }[state]!,
  'checkout_url': state == 'pending' ? url : null,
  'expires_at_display': '24/11/2026 12:30:00',
};
http.Response json(Object data, [int code = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  code,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Future<void> tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder.hitTestable());
  await tester.pumpAndSettle();
}

Future<void> lifecycle(WidgetTester tester, AppLifecycleState state) async {
  // Follow the engine channel so Flutter synthesizes inactive/hidden transitions.
  tester.binding.channelBuffers.push(
    SystemChannels.lifecycle.name,
    const StringCodec().encodeMessage(state.toString()),
    (_) {},
  );
  await tester.pump();
}

Future<List<FlowPaymentExit?>> open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler, {
  FlowLauncher? launcher,
  Map<String, dynamic>? draft,
  ValueChanged<Map<String, dynamic>?>? remember,
}) async {
  await lifecycle(tester, AppLifecycleState.resumed);
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  addTearDown(() async {
    await tester.pumpWidget(const SizedBox.shrink());
  });
  final results = <FlowPaymentExit?>[];
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            onPressed: () async {
              final result = await Navigator.push<FlowPaymentExit>(
                context,
                MaterialPageRoute(
                  builder: (_) => FlowPaymentPage(
                    accessToken: 'synthetic-access',
                    charge: charge(),
                    draft: draft,
                    remember: remember ?? (_) {},
                    launcher: launcher ?? (_) async => true,
                    clientFactory: () => MockClient((request) async {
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
              );
              results.add(result);
            },
            child: const Text('Abrir pago'),
          ),
        ),
      ),
    ),
  );
  await tap(tester, find.text('Abrir pago'));
  return results;
}

Future<void> submit(WidgetTester tester) async {
  await tester.enterText(find.byType(TextFormField), 'persona@example.invalid');
  await tap(tester, find.text('Continuar con Flow'));
}

void main() {
  test('Solo se permite checkout HTTPS de Sandbox con un token y sin credenciales', () {
    expect(validateFlowCheckout(checkout).host, 'sandbox.flow.cl');
    for (final value in [
      'https://www.flow.cl/pay?token=synthetic_flow_token_0123456789',
      'http://sandbox.flow.cl/pay?token=synthetic_flow_token_0123456789',
      '$checkout&redirect=https://evil.invalid',
      '$checkout#fragment',
      'https://user@sandbox.flow.cl/pay?token=synthetic_flow_token_0123456789',
      'javascript:alert(1)',
      'https://sandbox.flow.cl/pay?token=short',
    ]) {
      expect(() => validateFlowCheckout(value), throwsFormatException);
    }
  });

  testWidgets(
    'Crea con UUID y correo; abre navegador sin enviar monto o secretos',
    (tester) async {
      final launches = <Uri>[];
      final bodies = <Map>[];
      await open(
        tester,
        (request) async {
          bodies.add(jsonDecode(request.body));
          expect(request.url.path, '/api/cobros/monthly/$chargeId/orden-flow/');
          return json({'order': order(), 'replayed': false}, 201);
        },
        launcher: (uri) async {
          launches.add(uri);
          return true;
        },
      );
      await submit(tester);
      expect(bodies.single.keys.toSet(), {'request_id', 'email'});
      expect(bodies.single['request_id'], matches(RegExp(r'^[0-9a-f-]{36}$')));
      expect(launches.single.toString(), checkout);
      expect(launches.single.toString(), isNot(contains('synthetic-access')));
      expect(find.text('Pagado en pruebas'), findsNothing);
      expect(find.textContaining('sin dinero real'), findsOneWidget);
    },
  );

  testWidgets('Correo inválido no crea orden', (tester) async {
    var calls = 0;
    await open(tester, (_) async {
      calls++;
      return json({});
    });
    await tap(tester, find.text('Continuar con Flow'));
    expect(find.text('Ingresa un correo válido.'), findsOneWidget);
    expect(calls, 0);
  });

  testWidgets('Un envío incierto se reintenta con el mismo UUID y correo', (
    tester,
  ) async {
    final bodies = <String>[];
    await open(tester, (request) async {
      bodies.add(request.body);
      if (bodies.length == 1) throw Exception('Controlled connection loss');
      return json({'order': order(state: 'unknown'), 'replayed': true}, 202);
    });
    await submit(tester);
    expect(find.textContaining('No pudimos confirmar'), findsOneWidget);
    await tap(tester, find.text('Reintentar el mismo envío'));
    expect(bodies.length, 2);
    expect(bodies[1], bodies[0]);
    expect(find.text('Creación por confirmar'), findsOneWidget);
  });

  testWidgets('Timeout conserva el envío sin declarar pago o rechazo', (
    tester,
  ) async {
    final pending = Completer<http.Response>();
    Map<String, dynamic>? saved;
    await open(
      tester,
      (_) => pending.future,
      remember: (value) => saved = value,
    );
    await tester.enterText(
      find.byType(TextFormField),
      'persona@example.invalid',
    );
    await tester.ensureVisible(find.text('Continuar con Flow'));
    await tester.tap(find.text('Continuar con Flow'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 21));
    await tester.pumpAndSettle();
    expect(saved?['body']['request_id'], isNotNull);
    expect(find.text('Reintentar el mismo envío'), findsOneWidget);
    pending.complete(json({'order': order()}, 201));
    await tester.pumpAndSettle();
    expect(find.text('Pagado en pruebas'), findsNothing);
  });

  testWidgets(
    'Volver del navegador consulta al servidor y solo muestra pago confirmado',
    (tester) async {
      var checks = 0;
      var launches = 0;
      await open(
        tester,
        (request) async {
          if (request.url.path.endsWith('/consultar/')) {
            checks++;
            return json({
              'order': order(state: 'paid'),
              'verification_confirmed': true,
            });
          }
          return json({'order': order()}, 201);
        },
        launcher: (_) async {
          launches++;
          return true;
        },
      );
      await submit(tester);
      expect(
        launches,
        1,
        reason:
            'La prueba debe abrir el navegador antes de simular su regreso.',
      );
      expect(find.text('Pagado en pruebas'), findsNothing);
      await lifecycle(tester, AppLifecycleState.paused);
      await tester.pump();
      await lifecycle(tester, AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(checks, 1);
      expect(find.text('Pagado en pruebas'), findsOneWidget);
      expect(find.text('Abrir Flow de nuevo'), findsNothing);
    },
  );

  testWidgets('Consulta incierta no abre de nuevo el navegador', (
    tester,
  ) async {
    var launches = 0;
    await open(
      tester,
      (request) async => request.url.path.endsWith('/consultar/')
          ? json({'order': order(), 'verification_confirmed': false}, 202)
          : json({'order': order()}, 201),
      launcher: (_) async {
        launches++;
        return true;
      },
    );
    await submit(tester);
    await tap(tester, find.text('Abrir Flow de nuevo'));
    expect(launches, 1);
    expect(
      find.textContaining('No se pudo confirmar la última consulta'),
      findsOneWidget,
    );
    expect(find.text('Pagado en pruebas'), findsNothing);
  });

  testWidgets('Un fallo al abrir navegador conserva la orden existente', (
    tester,
  ) async {
    var creates = 0;
    await open(tester, (request) async {
      if (request.url.path.endsWith('/consultar/'))
        return json({'order': order(), 'verification_confirmed': true});
      creates++;
      return json({'order': order()}, 201);
    }, launcher: (_) async => false);
    await submit(tester);
    expect(
      find.textContaining('No pudimos abrir el navegador'),
      findsOneWidget,
    );
    await tap(tester, find.text('Abrir Flow de nuevo'));
    expect(creates, 1);
  });

  testWidgets('Un enlace ajeno nunca se abre', (tester) async {
    var launches = 0;
    await open(
      tester,
      (_) async => json({
        'order': {
          ...order(),
          'checkout_url':
              'https://evil.invalid/?token=synthetic_flow_token_0123456789',
        },
      }, 201),
      launcher: (_) async {
        launches++;
        return true;
      },
    );
    await submit(tester);
    expect(launches, 0);
    expect(find.textContaining('No pudimos confirmar'), findsOneWidget);
  });

  testWidgets('Revocación de permiso borra datos y el envío de la pantalla', (
    tester,
  ) async {
    Map<String, dynamic>? saved;
    await open(
      tester,
      (request) async => request.url.path.endsWith('/consultar/')
          ? json({}, 403)
          : json({'order': order()}, 201),
      remember: (value) => saved = value,
    );
    await submit(tester);
    await tap(tester, find.text('Comprobar estado'));
    expect(saved, isNull);
    expect(find.text('Martina Rojas Solís'), findsNothing);
    expect(find.text('Abrir Flow de nuevo'), findsNothing);
    expect(find.textContaining('Ya no tienes autorización'), findsOneWidget);
  });

  for (final invalid in <String, Map<String, dynamic>>{
    'monto': {'amount': 1},
    'cobro': {'charge_id': '00000000-0000-4000-8000-000000000099'},
    'moneda': {'currency': 'UF'},
    'ambiente': {'environment': 'production'},
  }.entries) {
    testWidgets(
      'Respuesta con ${invalid.key} discordante no abre el navegador',
      (tester) async {
        var launches = 0;
        await open(
          tester,
          (_) async => json({
            'order': {...order(), ...invalid.value},
          }, 201),
          launcher: (_) async {
            launches++;
            return true;
          },
        );
        await submit(tester);
        expect(launches, 0);
        expect(find.textContaining('No pudimos confirmar'), findsOneWidget);
      },
    );
  }

  testWidgets(
    'Una respuesta recibida con la app en segundo plano no abre navegador',
    (tester) async {
      final pending = Completer<http.Response>();
      var launches = 0;
      await open(
        tester,
        (_) => pending.future,
        launcher: (_) async {
          launches++;
          return true;
        },
      );
      await tester.enterText(
        find.byType(TextFormField),
        'persona@example.invalid',
      );
      await tester.ensureVisible(find.text('Continuar con Flow'));
      await tester.tap(find.text('Continuar con Flow'));
      await tester.pump();
      await lifecycle(tester, AppLifecycleState.paused);
      pending.complete(json({'order': order()}, 201));
      await tester.pump();
      await lifecycle(tester, AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(launches, 0);
    },
  );

  testWidgets('Sesión vencida sale y limpia el envío pendiente', (
    tester,
  ) async {
    Map<String, dynamic>? saved;
    final results = await open(
      tester,
      (_) async => json({}, 401),
      remember: (value) => saved = value,
    );
    await submit(tester);
    expect(results, [FlowPaymentExit.expired]);
    expect(saved, isNull);
  });

  testWidgets(
    'Salir antes de la respuesta no abre Flow ni restaura la pantalla',
    (tester) async {
      final pending = Completer<http.Response>();
      var launches = 0;
      await open(
        tester,
        (_) => pending.future,
        launcher: (_) async {
          launches++;
          return true;
        },
      );
      await tester.enterText(
        find.byType(TextFormField),
        'persona@example.invalid',
      );
      await tester.ensureVisible(find.text('Continuar con Flow'));
      await tester.tap(find.text('Continuar con Flow'));
      await tester.pump();
      await tester.pageBack();
      await tester.pump(const Duration(milliseconds: 16));
      pending.complete(json({'order': order()}, 201));
      await tester.pumpAndSettle();
      expect(launches, 0);
      expect(find.text('Abrir pago'), findsOneWidget);
    },
  );

  testWidgets(
    'Solo un rechazo verificado permite crear un nuevo identificador',
    (tester) async {
      final bodies = <String>[];
      await open(tester, (request) async {
        bodies.add(request.body);
        return json({'order': order(state: 'rejected')}, 201);
      });
      await submit(tester);
      await tap(tester, find.text('Nuevo intento'));
      await tap(tester, find.text('Continuar con Flow'));
      expect(bodies.length, 2);
      expect(
        jsonDecode(bodies[0])['request_id'],
        isNot(jsonDecode(bodies[1])['request_id']),
      );
    },
  );

  testWidgets('Excedente verificado pide conciliación y no ofrece otro pago', (
    tester,
  ) async {
    await open(
      tester,
      (_) async => json({'order': order(state: 'excess')}, 201),
    );
    await submit(tester);
    expect(
      find.textContaining('Administración debe conciliarlo'),
      findsOneWidget,
    );
    expect(find.text('Nuevo intento'), findsNothing);
    expect(find.text('Abrir Flow de nuevo'), findsNothing);
  });

  testWidgets('Mis cobros ofrece pago autorizado y recarga al volver', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1000, 1800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    var loads = 0;
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: MonthlyChargesPage(
          accessToken: 'synthetic-access',
          clientFactory: () => MockClient((request) async {
            loads++;
            return json({
              'results': [charge()],
              'can_issue': false,
              'consolidated': true,
              'current_month': '2026-11',
              'summary': {
                'payable_amount': 30000,
                'overdue_amount': 0,
                'scheduled_amount': 0,
              },
              'next': null,
            });
          }),
          paymentLauncher: (_) async => true,
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tap(tester, find.text('Pagar en Flow · prueba'));
    expect(find.text('Tu correo para este pago'), findsOneWidget);
    await tap(tester, find.text('Volver a Mis cobros'));
    expect(loads, 2);
    expect(find.text('Mis cobros'), findsOneWidget);
  });
}
