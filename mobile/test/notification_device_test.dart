import 'dart:async';

import 'package:http/testing.dart';

import 'package:club_ayuwn/main.dart';
import 'package:club_ayuwn/notification_settings_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:club_ayuwn/notification_device_controller.dart';

import 'support/notification_device_scenarios.dart';

Future<DeviceHarness> openSettings(WidgetTester tester) async {
  final fixture = DeviceHarness();
  addTearDown(fixture.close);
  // pumpWidget drains initialization microtasks under Flutter's fake clock.
  // Awaiting the harness's zero-delay timer here would wait before any pump.
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: NotificationSettingsPage(controller: fixture.controller),
    ),
  );
  return fixture;
}

void main() {
  test(
    'La expiración elimina acceso local sin retirar el registro de Firebase',
    () async {
      final fixture = DeviceHarness();
      addTearDown(fixture.close);
      await fixture.ready();
      await fixture.controller.activate();
      expect(fixture.controller.enabled, isTrue);
      final unregisters = fixture.gateway.unregistrations;
      final calls = fixture.calls.length;
      fixture.controller.expireSession();
      await fixture.ready();
      expect(fixture.controller.enabled, isFalse);
      expect(fixture.controller.canDisable, isFalse);
      expect(fixture.gateway.unregistrations, unregisters);
      await fixture.controller.activate();
      expect(fixture.calls.length, calls);
      expect(fixture.path('/logout/'), isEmpty);
    },
  );

  test('La confirmación tardía no restaura una sesión vencida', () async {
    final fixture = DeviceHarness();
    addTearDown(fixture.close);
    await fixture.ready();
    final pending = Completer<http.Response>();
    fixture.confirm = (_, __) => pending.future;
    final activation = fixture.controller.activate();
    await until(() => fixture.path('/confirm/').isNotEmpty);
    final unregisters = fixture.gateway.unregistrations;
    fixture.controller.expireSession();
    pending.complete(DeviceHarness.json({'registered': true}, 200));
    await activation;
    expect(fixture.controller.enabled, isFalse);
    expect(fixture.controller.canDisable, isFalse);
    expect(fixture.gateway.unregistrations, unregisters);
  });

  test('Cambiar de cuenta después del vencimiento vuelve a comprobar el dispositivo', () async {
    final fixture = DeviceHarness();
    addTearDown(fixture.close);
    await fixture.ready();
    await fixture.controller.activate();
    final unregisters = fixture.gateway.unregistrations;
    fixture.controller.expireSession();
    fixture.controller.attachSession('synthetic-session-B');
    await fixture.ready();
    expect(fixture.gateway.unregistrations, unregisters + 1);
    await fixture.controller.activate();
    expect(fixture.controller.enabled, isTrue);
    expect(
      fixture.path('/confirm/').last.headers['Authorization'],
      'Bearer synthetic-session-B',
    );
    await fixture.controller.endSession();
    expect(fixture.gateway.unregistrations, unregisters + 2);
  });

  testWidgets(
    'Vencer la sesión vuelve al login sin cancelar las notificaciones autorizadas',
    (tester) async {
      final fixture = DeviceHarness();
      fixture.gateway.automaticState = NotificationPermission.granted;
      addTearDown(fixture.close);
      var expired = false;
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: NoSplash.splashFactory),
          home: LoginPage(
            noticePollInterval: const Duration(seconds: 10),
            notificationController: fixture.controller,
            clientFactory: () => MockClient((request) async {
              if (request.url.path == '/api/avisos/no-leidos/') {
                return expired
                    ? http.Response('', 401)
                    : DeviceHarness.json({'unread_count': 0}, 200);
              }
              final client = fixture.clientFactory();
              try {
                final forwarded = http.Request(request.method, request.url)
                  ..headers.addAll(request.headers)
                  ..bodyBytes = request.bodyBytes
                  ..followRedirects = request.followRedirects;
                return await http.Response.fromStream(
                  await client.send(forwarded),
                );
              } finally {
                client.close();
              }
            }),
          ),
        ),
      );
      await tester.enterText(
        find.byType(TextFormField).at(0),
        'apoderada.ficticia',
      );
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'frase ficticia de prueba',
      );
      await tester.tap(find.text('Iniciar sesión'));
      await tester.pumpAndSettle();
      expect(fixture.controller.enabled, isTrue);
      final unregistrations = fixture.gateway.unregistrations;
      final logouts = fixture.path('/logout/').length;
      expired = true;
      await tester.pump(const Duration(seconds: 11));
      await tester.pumpAndSettle();
      expect(find.text('Iniciar sesión'), findsOneWidget);
      expect(fixture.controller.enabled, isFalse);
      expect(fixture.gateway.unregistrations, unregistrations);
      expect(fixture.path('/logout/').length, logouts);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  for (final scenario in deviceScenarios()) {
    test(scenario.name, () => runDeviceScenario(scenario));
  }

  testWidgets(
    'Iniciar sesión vincula automáticamente y deja disponible el menú',
    (tester) async {
      tester.view.physicalSize = const Size(1000, 1500);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final fixture = DeviceHarness();
      fixture.gateway.automaticState = NotificationPermission.granted;
      addTearDown(fixture.close);
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: NoSplash.splashFactory),
          home: LoginPage(
            noticePollInterval: Duration.zero,
            clientFactory: fixture.clientFactory,
            notificationController: fixture.controller,
          ),
        ),
      );
      await tester.enterText(find.byType(TextFormField).at(0), 'camila.rivera');
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'frase ficticia de verificación',
      );
      await tester.tap(find.text('Iniciar sesión'));
      await tester.pumpAndSettle();
      expect(find.text('Consultar alumnas'), findsOneWidget);
      expect(fixture.controller.enabled, isTrue);
      expect(fixture.path('/confirm/').length, 1);
      await tester.tap(find.text('Más'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Notificaciones'));
      await tester.pumpAndSettle();
      expect(
        find.text('Este dispositivo quedó vinculado a tu cuenta.'),
        findsOneWidget,
      );
      expect(find.text('Desactivar en este dispositivo'), findsOneWidget);
      expect(find.text('Activar en este dispositivo'), findsNothing);
    },
  );

  testWidgets(
    'Activa con una acción expresa y muestra solo la confirmación genérica',
    (tester) async {
      final fixture = await openSettings(tester);
      expect(fixture.gateway.registrations, 0);
      await tester.tap(find.text('Activar en este dispositivo'));
      await tester.pumpAndSettle();
      expect(
        find.text('Este dispositivo quedó vinculado a tu cuenta.'),
        findsOneWidget,
      );
      expect(find.text('Desactivar en este dispositivo'), findsOneWidget);
      expect(find.textContaining(testFid), findsNothing);
      expect(find.textContaining(testNonce), findsNothing);
    },
  );

  testWidgets(
    'Denegar el permiso conserva la pantalla y no registra la cuenta',
    (tester) async {
      final fixture = await openSettings(tester);
      fixture.gateway.permission = false;
      await tester.tap(find.text('Activar en este dispositivo'));
      await tester.pumpAndSettle();
      expect(find.textContaining('desactivadas en Android'), findsOneWidget);
      expect(find.text('Activar en este dispositivo'), findsOneWidget);
      expect(fixture.calls, isEmpty);
    },
  );

  testWidgets(
    'Desactivar espera al servidor y permite reintentar una denegación',
    (tester) async {
      final fixture = await openSettings(tester);
      await tester.tap(find.text('Activar en este dispositivo'));
      await tester.pumpAndSettle();
      final pending = Completer<http.Response>();
      fixture.disable = (_, __) => pending.future;
      await tester.tap(find.text('Desactivar en este dispositivo'));
      await tester.pump();
      expect(
        find.textContaining('Notificaciones desactivadas para esta cuenta'),
        findsNothing,
      );
      pending.complete(http.Response('', 503));
      await tester.pumpAndSettle();
      expect(find.text('Reintentar desactivación'), findsOneWidget);
      expect(find.textContaining('No pudimos confirmar'), findsOneWidget);
      fixture.disable = null;
      await tester.tap(find.text('Reintentar desactivación'));
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Notificaciones desactivadas en este dispositivo. No se activarán automáticamente al volver a entrar.',
        ),
        findsOneWidget,
      );
      expect(find.text('Activar en este dispositivo'), findsOneWidget);
    },
  );

  testWidgets(
    'Una apoderada abre Notificaciones y cerrar sesión limpia su vinculación local',
    (tester) async {
      tester.view.physicalSize = const Size(1000, 1500);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final fixture = DeviceHarness();
      addTearDown(fixture.close);
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: NoSplash.splashFactory),
          home: LoginPage(
            noticePollInterval: Duration.zero,
            clientFactory: fixture.clientFactory,
            notificationController: fixture.controller,
          ),
        ),
      );
      await tester.enterText(find.byType(TextFormField).at(0), 'camila.rivera');
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'frase ficticia de verificación',
      );
      await tester.tap(find.text('Iniciar sesión'));
      await tester.pumpAndSettle();
      expect(find.byTooltip('Avisos pendientes'), findsOneWidget);
      expect(find.text('Cuentas y acceso'), findsNothing);
      await tester.tap(find.text('Más'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Notificaciones'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Activar en este dispositivo'));
      await tester.pumpAndSettle();
      expect(fixture.controller.enabled, isTrue);
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(NavigationRail),
          matching: find.text('Cerrar sesión'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Iniciar sesión'), findsOneWidget);
      expect(fixture.controller.enabled, isFalse);
      expect(fixture.controller.canDisable, isFalse);
      expect(fixture.gateway.unregistrations, greaterThanOrEqualTo(3));
    },
  );
}
