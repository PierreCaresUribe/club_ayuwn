import 'dart:async';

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
      await tester.tap(find.descendant(of: find.byType(NavigationRail), matching: find.text('Cerrar sesión')));
      await tester.pumpAndSettle();
      expect(find.text('Iniciar sesión'), findsOneWidget);
      expect(fixture.controller.enabled, isFalse);
      expect(fixture.controller.canDisable, isFalse);
      expect(fixture.gateway.unregistrations, greaterThanOrEqualTo(3));
    },
  );
}
