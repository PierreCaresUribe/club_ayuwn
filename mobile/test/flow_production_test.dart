import 'package:club_ayuwn/flow_payment_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';

import 'dart:convert';

import 'flow_payment_test.dart' as sandbox;
import 'payment_history_test.dart' as history;

const liveCheckout =
    'https://www.flow.cl/app/web/pay.php?token=synthetic_live_token_0123456789';
Map<String, dynamic> liveCharge() => {
  ...sandbox.charge(),
  'kind': 'extraordinary',
  'amount': 351,
  'flow_environment': 'production',
  'flow_merchant_name': 'Comercio sintético autorizado',
};
Map<String, dynamic> liveOrder() => {
  ...sandbox.order(),
  'kind': 'extraordinary',
  'amount': 351,
  'environment': 'production',
  'is_test': false,
  'merchant_name': 'Comercio sintético autorizado',
  'checkout_url': liveCheckout,
};

Future<void> open(
  WidgetTester tester,
  Map<String, dynamic> response,
  List<Map<String, dynamic>> requests,
  List<Uri> launches, {
  bool openBrowserOnTap = false,
  Map<String, dynamic>? verification,
}) async {
  await sandbox.lifecycle(tester, AppLifecycleState.resumed);
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  addTearDown(() async => tester.pumpWidget(const SizedBox.shrink()));
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: FlowPaymentPage(
        accessToken: 'synthetic-session',
        charge: liveCharge(),
        remember: (_) {},
        openBrowserOnTap: openBrowserOnTap,
        clientFactory: () => MockClient((request) async {
          requests.add(jsonDecode(request.body));
          if (request.url.path.endsWith('/consultar/') && verification != null)
            return sandbox.json(verification);
          return sandbox.json({'order': response}, 201);
        }),
        launcher: (uri) async {
          launches.add(uri);
          return true;
        },
      ),
    ),
  );
  await tester.pumpAndSettle();
  await tester.enterText(find.byType(TextFormField), 'payer@example.org');
}

Future<void> start(WidgetTester tester) async {
  await tester.tap(find.text('Continuar con Flow real'));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}

void main() {
  testWidgets(
    'Historial identifica un pago real y conserva esa distinción en el detalle',
    (tester) async {
      final row = {
        ...history.payment(),
        'amount': 351,
        'environment': 'production',
        'is_test': false,
        'status_name': 'Pagado · Flow real',
        'method_name': 'Flow real',
        'registered_by_name': 'Flow real',
      };
      await history.open(
        tester,
        (request) async => request.url.path == '/api/pagos/historial/'
            ? history.json(history.listing([row]))
            : history.json({'payment': row}),
      );
      expect(find.text('Flow real'), findsWidgets);
      await history.tap(tester, find.text('Ver detalle'));
      expect(find.text('Registro de pago real de Club Ayüwn'), findsOneWidget);
      expect(find.text('Registro de prueba de Club Ayüwn'), findsNothing);
    },
  );

  testWidgets(
    'Historial rechaza un pago de producción etiquetado como simulación',
    (tester) async {
      final row = {
        ...history.payment(),
        'environment': 'production',
        'is_test': true,
      };
      await history.open(
        tester,
        (_) async => history.json(history.listing([row])),
      );
      expect(
        find.textContaining('No pudimos consultar los pagos'),
        findsOneWidget,
      );
      expect(find.text('Emilia Rojas Solís'), findsNothing);
    },
  );

  test('Cada entorno admite exclusivamente su destino oficial', () {
    expect(
      validateFlowCheckout(liveCheckout, environment: 'production').host,
      'www.flow.cl',
    );
    expect(() => validateFlowCheckout(liveCheckout), throwsFormatException);
    expect(
      () => validateFlowCheckout(sandbox.checkout, environment: 'production'),
      throwsFormatException,
    );
    expect(
      () => validateFlowCheckout(liveCheckout, environment: 'unknown'),
      throwsFormatException,
    );
  });

  testWidgets('Cancelar el aviso de dinero real no crea orden ni abre Flow', (
    tester,
  ) async {
    final requests = <Map<String, dynamic>>[], launches = <Uri>[];
    await open(tester, liveOrder(), requests, launches);
    await start(tester);
    expect(
      find.textContaining(
        '351 CLP. Comercio receptor: Comercio sintético autorizado',
      ),
      findsOneWidget,
    );
    expect(requests, isEmpty);
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(requests, isEmpty);
    expect(launches, isEmpty);
  });

  testWidgets(
    'Aceptar crea una sola orden sin importe editable y abre Flow real',
    (tester) async {
      final requests = <Map<String, dynamic>>[], launches = <Uri>[];
      await open(tester, liveOrder(), requests, launches);
      await start(tester);
      await tester.tap(find.text('Continuar a Flow real'));
      await tester.pumpAndSettle();
      expect(requests, hasLength(1));
      expect(requests.single.keys.toSet(), {
        'request_id',
        'email',
        'confirm_real_payment',
      });
      expect(requests.single['confirm_real_payment'], isTrue);
      expect(launches.single.host, 'www.flow.cl');
      expect(
        find.textContaining('Este cobro mueve dinero real'),
        findsOneWidget,
      );
      expect(find.textContaining('Prueba sin dinero real'), findsNothing);
    },
  );

  testWidgets(
    'Web abre la orden existente solo con un clic directo y sin otra petición',
    (tester) async {
      final requests = <Map<String, dynamic>>[], launches = <Uri>[];
      await open(
        tester,
        liveOrder(),
        requests,
        launches,
        openBrowserOnTap: true,
      );
      await start(tester);
      await tester.tap(find.text('Continuar a Flow real'));
      await tester.pumpAndSettle();
      expect(requests, hasLength(1));
      expect(launches, isEmpty);
      expect(find.text('Abrir Flow'), findsOneWidget);
      await tester.tap(find.text('Abrir Flow'));
      expect(
        launches,
        hasLength(1),
        reason:
            'El launcher se llama antes de esperar cualquier Future de red.',
      );
      await tester.pumpAndSettle();
      expect(requests, hasLength(1));
      expect(launches.single.toString(), liveCheckout);
    },
  );

  testWidgets('Web bloquea abrir después de una consulta incierta', (
    tester,
  ) async {
    final requests = <Map<String, dynamic>>[], launches = <Uri>[];
    await open(
      tester,
      liveOrder(),
      requests,
      launches,
      openBrowserOnTap: true,
      verification: {'order': liveOrder(), 'verification_confirmed': false},
    );
    await start(tester);
    await tester.tap(find.text('Continuar a Flow real'));
    await tester.pumpAndSettle();
    await sandbox.tap(tester, find.text('Comprobar estado'));
    final button = tester.widget<OutlinedButton>(
      find.widgetWithText(OutlinedButton, 'Abrir Flow'),
    );
    expect(button.onPressed, isNull);
    expect(launches, isEmpty);
    expect(requests, hasLength(2));
  });

  testWidgets(
    'Web sin enlace autorizado no ofrece abrir ni lanza el navegador',
    (tester) async {
      final requests = <Map<String, dynamic>>[], launches = <Uri>[];
      await open(
        tester,
        {...liveOrder(), 'checkout_url': null},
        requests,
        launches,
        openBrowserOnTap: true,
      );
      await start(tester);
      await tester.tap(find.text('Continuar a Flow real'));
      await tester.pumpAndSettle();
      expect(find.text('Abrir Flow'), findsNothing);
      expect(launches, isEmpty);
      expect(find.text('Comprobar estado'), findsOneWidget);
    },
  );

  for (final invalid in [
    {'checkout_url': sandbox.checkout},
    {'is_test': true},
    {'environment': 'sandbox'},
    {'merchant_name': 'Otro receptor'},
  ]) {
    testWidgets(
      'Rechaza mezcla o cambio de entorno/receptor: ${invalid.keys.single}',
      (tester) async {
        final requests = <Map<String, dynamic>>[], launches = <Uri>[];
        await open(tester, {...liveOrder(), ...invalid}, requests, launches);
        await start(tester);
        await tester.tap(find.text('Continuar a Flow real'));
        await tester.pumpAndSettle();
        expect(launches, isEmpty);
        expect(
          find.textContaining('No pudimos confirmar el resultado'),
          findsOneWidget,
        );
      },
    );
  }

  testWidgets('Un pago real confirmado se muestra sin etiqueta de simulación', (
    tester,
  ) async {
    final requests = <Map<String, dynamic>>[], launches = <Uri>[];
    await open(
      tester,
      {
        ...liveOrder(),
        'state': 'paid',
        'state_name': 'Pagado · Flow real',
        'checkout_url': null,
      },
      requests,
      launches,
    );
    await start(tester);
    await tester.tap(find.text('Continuar a Flow real'));
    await tester.pumpAndSettle();
    expect(find.text('Pagado · Flow real'), findsOneWidget);
    expect(
      find.textContaining('El servidor confirmó el pago real con Flow'),
      findsOneWidget,
    );
    expect(find.text('Pagado en pruebas'), findsNothing);
    expect(launches, isEmpty);
  });
}
