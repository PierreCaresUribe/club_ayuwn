import 'dart:async';
import 'dart:convert';

import 'package:club_ayuwn/main.dart';
import 'package:club_ayuwn/club_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _unconfirmed =
    'Saliste de la app en este dispositivo. No pudimos confirmar el cierre de la sesión en el servidor.';

class _TrackedClient extends MockClient {
  _TrackedClient(super.handler);

  bool closed = false;

  @override
  void close() {
    closed = true;
    super.close();
  }
}

Future<List<_TrackedClient>> _signIn(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) onLogout,
) async {
  tester.view.physicalSize = const Size(1000, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final clients = <_TrackedClient>[];
  await tester.pumpWidget(
    MaterialApp(
      // These tests exercise session handling without GPU shader assets.
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: LoginPage(
        noticePollInterval: Duration.zero,
        clientFactory: () {
          final client = _TrackedClient((request) async {
            expect(request.followRedirects, isFalse);
            if (request.url.path == '/api/avisos/no-leidos/')
              return http.Response('{"unread_count":0}', 200);
            expect(request.method, 'POST');
            if (request.url.path == '/api/auth/login/') {
              expect(jsonDecode(request.body)['username'], 'persona.ficticia');
              return http.Response(
                jsonEncode({
                  'access': 'test-only-token',
                  'role': 'super_admin',
                }),
                200,
              );
            }
            expect(request.url.path, '/api/auth/logout/');
            expect(request.headers['Authorization'], 'Bearer test-only-token');
            expect(request.body, isEmpty);
            return onLogout(request);
          });
          clients.add(client);
          return client;
        },
      ),
    ),
  );
  await tester.enterText(find.byType(TextFormField).at(0), 'persona.ficticia');
  await tester.enterText(
    find.byType(TextFormField).at(1),
    'Una frase de prueba sin credenciales reales',
  );
  await tester.tap(find.text('Iniciar sesión'));
  await tester.pumpAndSettle();
  expect(find.text('Personas del club'), findsOneWidget);
  expect(find.byType(ClubShell), findsOneWidget);
  expect(find.text('Finanzas'), findsOneWidget);
  return clients;
}

void _expectLocalExit(WidgetTester tester) {
  expect(find.byType(ClubShell), findsNothing);
  expect(find.byType(NavigationRail), findsNothing);
  expect(find.byType(NavigationBar), findsNothing);
  expect(find.text('Personas del club'), findsNothing);
  expect(find.text('Cuentas y acceso'), findsNothing);
  expect(find.text('Avisos del club'), findsNothing);
  expect(find.text('Cerrar sesión'), findsNothing);
  for (final field in tester.widgetList<TextFormField>(
    find.byType(TextFormField),
  )) {
    expect(field.controller!.text, isEmpty);
  }
}

void main() {
  testWidgets('Muestra el formulario de inicio de sesión', (tester) async {
    await tester.pumpWidget(const MyApp());

    expect(find.text('Usuario'), findsOneWidget);
    expect(find.text('Contraseña'), findsOneWidget);
    expect(find.text('Iniciar sesión'), findsOneWidget);
  });

  testWidgets('Sale antes de recibir la confirmación del servidor', (
    tester,
  ) async {
    final pending = Completer<http.Response>();
    final clients = await _signIn(tester, (_) => pending.future);
    await tester.tap(find.text('Cerrar sesión'));
    await tester.pump();
    _expectLocalExit(tester);
    expect(find.text('Cerrando sesión…'), findsOneWidget);
    expect(
      tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
      isNull,
    );

    pending.complete(http.Response('', 204));
    await tester.pumpAndSettle();
    _expectLocalExit(tester);
    expect(find.text(_unconfirmed), findsNothing);
    expect(clients.every((client) => client.closed), isTrue);
    expect(
      tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
      isNotNull,
    );
  });

  for (final status in [401, 503, 302]) {
    testWidgets('Sale localmente con respuesta HTTP $status', (tester) async {
      final clients = await _signIn(
        tester,
        (_) async => http.Response('', status),
      );
      await tester.tap(find.text('Cerrar sesión'));
      await tester.pumpAndSettle();
      _expectLocalExit(tester);
      expect(
        find.text(_unconfirmed),
        status == 401 ? findsNothing : findsOneWidget,
      );
      expect(clients.every((client) => client.closed), isTrue);
    });
  }

  testWidgets('Sale sin red y permite volver a escribir credenciales', (
    tester,
  ) async {
    final clients = await _signIn(tester, (_) async {
      throw http.ClientException('Simulated offline connection');
    });
    await tester.tap(find.text('Cerrar sesión'));
    await tester.pumpAndSettle();
    _expectLocalExit(tester);
    expect(find.text(_unconfirmed), findsOneWidget);
    expect(clients.every((client) => client.closed), isTrue);
    expect(
      tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
      isNotNull,
    );
  });

  testWidgets('El timeout y una respuesta tardía no restauran el acceso', (
    tester,
  ) async {
    final pending = Completer<http.Response>();
    final clients = await _signIn(tester, (_) => pending.future);
    await tester.tap(find.text('Cerrar sesión'));
    await tester.pump();
    _expectLocalExit(tester);
    await tester.pump(const Duration(seconds: 11));
    await tester.pumpAndSettle();
    expect(find.text(_unconfirmed), findsOneWidget);
    expect(clients.every((client) => client.closed), isTrue);
    pending.complete(http.Response('', 204));
    await tester.pumpAndSettle();
    _expectLocalExit(tester);
    expect(find.text(_unconfirmed), findsOneWidget);
  });

  testWidgets('Terminar el cierre después de salir de la pantalla no falla', (
    tester,
  ) async {
    final pending = Completer<http.Response>();
    final clients = await _signIn(tester, (_) => pending.future);
    await tester.tap(find.text('Cerrar sesión'));
    await tester.pump();
    await tester.pumpWidget(const SizedBox());
    pending.complete(http.Response('', 204));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(clients.every((client) => client.closed), isTrue);
  });
}
