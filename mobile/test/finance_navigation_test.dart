import 'dart:convert';

import 'package:club_ayuwn/club_shell.dart';
import 'package:club_ayuwn/finance_page.dart';
import 'package:club_ayuwn/monthly_charges_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'people_navigation_test.dart' as fixtures show open, tap, capture;

http.Response reply(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=UTF-8'},
);

Future<http.Response> financialRead(
  http.Request request, {
  bool guardian = false,
}) async {
  expect(
    request.method,
    'GET',
    reason: 'Navegar no debe crear cobros ni iniciar pagos.',
  );
  expect(request.followRedirects, false);
  expect(request.headers['Authorization'], 'Bearer test-session');
  switch (request.url.path) {
    case '/api/mensualidades/':
      return reply({
        'results': [],
        'count': 0,
        'next': null,
        'current_month': '2026-11',
        'can_issue': !guardian,
        if (guardian) 'consolidated': true,
        if (guardian)
          'summary': {
            'payable_amount': 0,
            'overdue_amount': 0,
            'scheduled_amount': 0,
          },
      });
    case '/api/cobros-extraordinarios/':
      return reply({
        'results': [],
        'count': 0,
        'next': null,
        'can_create': true,
        'current_month': '2026-11',
        'next_collection_month': '2026-12',
      });
    case '/api/tarifas/':
      return reply({
        'results': [],
        'count': 0,
        'next': null,
        'month': '2026-11',
        'kind': 'group',
      });
    case '/api/pagos/historial/':
      return reply({
        'results': [],
        'count': 0,
        'next': null,
        'current_month': '2026-11',
      });
    case '/api/pagos/flow/ordenes/':
      return reply({'results': [], 'count': 0, 'next': null});
    default:
      throw StateError('Ruta inesperada ${request.url.path}');
  }
}

Widget shell(
  http.Client Function() factory, {
  String role = 'super_admin',
  VoidCallback? expired,
}) => ClubShell(
  role: role,
  onLogout: () {},
  onSessionExpired: expired ?? () {},
  buildModule: (module) => switch (module) {
    ClubModule.finances => FinancePage(
      accessToken: 'test-session',
      clientFactory: factory,
    ),
    ClubModule.charges => MonthlyChargesPage(
      accessToken: 'test-session',
      clientFactory: factory,
    ),
    _ => const Scaffold(body: Text('Otro módulo')),
  },
);

void main() {
  testWidgets(
    'Finanzas es una entrada única y no consulta ni modifica cobros al abrirla',
    (tester) async {
      final calls = <String>[];
      await fixtures.open(
        tester,
        shell(
          () => MockClient((r) async {
            calls.add(r.url.path);
            return financialRead(r);
          }),
        ),
      );
      await fixtures.tap(tester, 'Finanzas');
      expect(find.byType(FinancePage), findsOneWidget);
      for (final name in [
        'Mensualidades',
        'Cobros extraordinarios',
        'Tarifas mensuales',
        'Pagos registrados',
        'Intentos de Flow',
      ]) {
        expect(find.text(name), findsOneWidget);
      }
      expect(calls, isEmpty);
      await fixtures.capture(tester, 'finance-mobile');
    },
  );

  for (final entry in <(String, String, String)>[
    ('Mensualidades', '/api/mensualidades/', 'Generar mensualidad'),
    (
      'Cobros extraordinarios',
      '/api/cobros-extraordinarios/',
      'Registrar cobro extraordinario',
    ),
    ('Tarifas mensuales', '/api/tarifas/', 'Configurar tarifa de grupo'),
    ('Pagos registrados', '/api/pagos/historial/', 'Historial de pagos'),
    ('Intentos de Flow', '/api/pagos/flow/ordenes/', 'Intentos de Flow'),
  ]) {
    testWidgets(
      'Finanzas abre ${entry.$1}, consulta solo su módulo y vuelve sin otra consulta',
      (tester) async {
        final calls = <String>[];
        await fixtures.open(
          tester,
          shell(
            () => MockClient((r) async {
              calls.add(r.url.path);
              return financialRead(r);
            }),
          ),
        );
        await fixtures.tap(tester, 'Finanzas');
        await fixtures.tap(tester, entry.$1);
        expect(calls, [entry.$2]);
        expect(find.text(entry.$3), findsWidgets);
        expect(find.byType(NavigationBar), findsOneWidget);
        if (entry.$1 == 'Mensualidades') {
          expect(find.text('Historial de pagos'), findsNothing);
          expect(find.text('Revisar intentos de Flow'), findsNothing);
          expect(find.text('Cobros extraordinarios'), findsNothing);
        }
        await tester.binding.handlePopRoute();
        await tester.pumpAndSettle();
        expect(find.byType(FinancePage), findsOneWidget);
        expect(calls, [entry.$2]);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Una sesión vencida en un módulo financiero se propaga hasta el dueño de la sesión',
    (tester) async {
      var expired = 0;
      await fixtures.open(
        tester,
        shell(
          () => MockClient((r) async => reply({}, 401)),
          expired: () => expired++,
        ),
      );
      await fixtures.tap(tester, 'Finanzas');
      await fixtures.tap(tester, 'Mensualidades');
      expect(expired, 1);
      expect(find.byType(FinancePage), findsNothing);
    },
  );

  for (final desktop in [false, true]) {
    testWidgets(
      'Configuración administrativa sigue accesible en ${desktop ? 'PC' : 'móvil'}',
      (tester) async {
        await fixtures.open(
          tester,
          shell(() => MockClient(financialRead)),
          size: desktop ? const Size(1280, 900) : const Size(412, 915),
        );
        if (desktop) {
          await fixtures.tap(tester, 'Finanzas');
          await tester.tap(
            find.descendant(
              of: find.byType(NavigationRail),
              matching: find.text('Configuración'),
            ),
          );
        } else {
          await tester.tap(find.byTooltip('Configuración'));
        }
        await tester.pumpAndSettle();
        expect(find.text('Notificaciones'), findsOneWidget);
        await tester.binding.handlePopRoute();
        await tester.pumpAndSettle();
        if (desktop) expect(find.byType(FinancePage), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Apoderado conserva Mis cobros unificado y el acceso a su historial',
    (tester) async {
      await fixtures.open(
        tester,
        shell(
          () => MockClient((r) => financialRead(r, guardian: true)),
          role: 'guardian',
        ),
      );
      expect(find.text('Finanzas'), findsNothing);
      expect(find.text('Finanzas del club'), findsNothing);
      await fixtures.tap(tester, 'Mis cobros');
      expect(find.text('Total pendiente actual'), findsOneWidget);
      expect(find.text('Historial de pagos'), findsOneWidget);
      expect(find.text('Generar mensualidad'), findsNothing);
      expect(find.text('Cobros extraordinarios'), findsNothing);
    },
  );

  for (final size in [const Size(320, 740), const Size(1280, 900)]) {
    testWidgets(
      'Finanzas mantiene accesos legibles a ${size.width} y texto ampliado',
      (tester) async {
        await fixtures.open(
          tester,
          shell(() => MockClient(financialRead)),
          size: size,
          scale: 1.4,
        );
        await fixtures.tap(tester, 'Finanzas');
        expect(tester.takeException(), isNull);
        await fixtures.capture(
          tester,
          size.width > 900 ? 'finance-desktop' : 'finance-large-text',
        );
      },
    );
  }
}
