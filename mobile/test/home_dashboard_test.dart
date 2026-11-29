import 'dart:convert';
import 'dart:io';

import 'package:club_ayuwn/appearance.dart';
import 'package:club_ayuwn/club_shell.dart';
import 'package:club_ayuwn/home_dashboard.dart';
import 'package:club_ayuwn/notice_inbox_controller.dart';
import 'package:club_ayuwn/student_portal_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'people_navigation_test.dart' as fixtures show open, tap, capture;

Widget shell(String role, {NoticeInboxController? inbox}) => ClubShell(
  role: role,
  inbox: inbox,
  onLogout: () {},
  onSessionExpired: () {},
  buildModule: (module) => Scaffold(
    appBar: AppBar(title: Text('Destino ${module.name}')),
    body: const Text('Contenido autorizado'),
  ),
);

Future<void> open(
  WidgetTester tester,
  Widget home, {
  Size size = const Size(412, 915),
  double scale = 1,
  Brightness brightness = Brightness.light,
}) => fixtures.open(
  tester,
  Theme(
    data: clubTheme(brightness).copyWith(
      splashFactory: NoSplash.splashFactory,
      textTheme: clubTheme(brightness).textTheme.apply(
        fontFamily: Platform.environment['CLUB_SCREENSHOT_FONT'] == null
            ? null
            : 'ClubPreview',
      ),
    ),
    child: home,
  ),
  size: size,
  scale: scale,
);

void main() {
  for (final role in ['super_admin', 'teacher', 'guardian']) {
    testWidgets(
      'Inicio $role conserva accesos propios y abre clases directamente',
      (tester) async {
        await open(tester, shell(role));
        expect(find.byType(HomeActionGrid), findsOneWidget);
        expect(find.text('Accesos directos'), findsOneWidget);
        expect(
          find.text('Finanzas del club'),
          role == 'super_admin' ? findsOneWidget : findsNothing,
        );
        expect(
          find.text('Personas del club'),
          role == 'super_admin' ? findsOneWidget : findsNothing,
        );
        expect(
          find.text('Mis cobros'),
          role == 'guardian' ? findsNWidgets(2) : findsNothing,
        );
        expect(
          find.text('Avisos de ausencia'),
          role == 'teacher' ? findsOneWidget : findsNothing,
        );
        await fixtures.tap(tester, 'Entrenamientos');
        expect(find.text('Destino training'), findsOneWidget);
        expect(find.text('Clases, asistencia y programación.'), findsNothing);
        await tester.binding.handlePopRoute();
        await tester.pumpAndSettle();
        await fixtures.tap(tester, 'Ver avisos');
        expect(find.text('Destino notices'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'El resumen usa el contador real; un fallo no inventa cero avisos',
    (tester) async {
      var count = 3, calls = 0;
      var offline = false;
      final inbox = NoticeInboxController(
        pollInterval: Duration.zero,
        clientFactory: () => MockClient((r) async {
          calls++;
          expect(r.method, 'GET');
          expect(r.url.path, '/api/avisos/no-leidos/');
          expect(r.headers['Authorization'], 'Bearer own-session');
          expect(r.followRedirects, false);
          if (offline) throw http.ClientException('offline');
          return http.Response(jsonEncode({'unread_count': count}), 200);
        }),
      );
      await tester.runAsync(() async {
        inbox.attachSession('own-session');
        await Future<void>.delayed(Duration.zero);
      });
      await open(tester, shell('guardian', inbox: inbox));
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pumpAndSettle();
      expect(inbox.unreadCount, 3, reason: 'Consultas del contador: $calls');
      expect(find.text('3 avisos sin leer'), findsOneWidget);
      expect(
        calls,
        1,
        reason: 'El diseño reutiliza el contador; no agrega consultas.',
      );
      count = 0;
      await tester.runAsync(inbox.refresh);
      await tester.pumpAndSettle();
      expect(find.text('Estás al día'), findsOneWidget);
      offline = true;
      await tester.runAsync(inbox.refresh);
      await tester.pumpAndSettle();
      expect(find.text('Estás al día'), findsNothing);
      expect(find.text('Mantente al día'), findsOneWidget);
      expect(find.text('No tienes avisos sin leer.'), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
      inbox.dispose();
    },
  );

  testWidgets('Una cuenta sin rol no muestra accesos a módulos ni avisos', (
    tester,
  ) async {
    await open(tester, shell('unknown'));
    expect(find.byType(HomeActionGrid), findsNothing);
    expect(find.byType(HomeNoticeSummary), findsNothing);
    expect(find.byTooltip('Avisos pendientes'), findsNothing);
    expect(find.textContaining('revise los permisos'), findsOneWidget);
  });

  for (final brightness in Brightness.values) {
    for (final size in [const Size(412, 915), const Size(1280, 900)]) {
      testWidgets('Tarjetas uniformes en ${size.width} y ${brightness.name}', (
        tester,
      ) async {
        await open(
          tester,
          shell('super_admin'),
          size: size,
          brightness: brightness,
        );
        final cards = find.descendant(
          of: find.byType(HomeActionGrid),
          matching: find.byType(Card),
        );
        expect(cards, findsNWidgets(4));
        final first = tester.getSize(cards.first);
        for (var i = 1; i < 4; i++) {
          expect(tester.getSize(cards.at(i)).width, closeTo(first.width, .1));
          expect(tester.getSize(cards.at(i)).height, closeTo(first.height, .1));
        }
        expect(tester.takeException(), isNull);
        await fixtures.capture(
          tester,
          'home-${size.width.toInt()}-${brightness.name}',
        );
      });
    }
  }

  testWidgets(
    'Inicio estrecho con texto grande permite llegar a todos los accesos',
    (tester) async {
      await open(
        tester,
        shell('guardian'),
        size: const Size(320, 700),
        scale: 2,
      );
      final card = find.byKey(const ValueKey('home-action-Mis cobros'));
    await tester.scrollUntilVisible(card, 250,
      scrollable: find.byType(Scrollable).first);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.tap(card);
      await tester.pumpAndSettle();
      expect(find.text('Destino charges'), findsOneWidget);
    },
  );

  testWidgets(
    'La portada de alumna muestra su ficha y atajos GET sin nuevos permisos',
    (tester) async {
      final sections = <String>[];
      final factory = () => MockClient((r) async {
        expect(r.method, 'GET');
        expect(r.followRedirects, false);
        expect(r.headers['Authorization'], 'Bearer own-student');
        expect(r.url.path, '/api/alumna/mi-informacion/');
        expect(r.url.queryParameters.keys.toSet(), {'section', 'page'});
        final section = r.url.queryParameters['section']!;
        sections.add(section);
        return http.Response.bytes(
          utf8.encode(
            jsonEncode({
              'student': {
                'display_name': 'Antonia Rojas Solís',
                'group_name': 'Grupo Mañana',
                'category_name': 'Intermedio',
              },
              'section': section,
              'count': 0,
              'results': [],
              'previous_page': null,
              'next_page': null,
            }),
          ),
          200,
        );
      });
      await open(
        tester,
        StudentPortalPage(
          accessToken: 'own-student',
          onLogout: () {},
          onSessionExpired: () {},
          clientFactory: factory,
        ),
      );
      expect(sections, ['profile']);
      expect(find.text('Antonia Rojas Solís'), findsOneWidget);
      expect(find.text('Grupo: Grupo Mañana'), findsOneWidget);
      expect(find.text('Categoría: Intermedio'), findsOneWidget);
      expect(find.text('Pagar'), findsNothing);
      expect(find.text('Registrar ausencia'), findsNothing);
      await fixtures.capture(tester, 'home-student');
      for (final entry in [
        ('Ver horarios', 'schedule'),
        ('Ver notas', 'evaluations'),
        ('Ver avisos', 'notices'),
      ]) {
        await fixtures.tap(tester, entry.$1);
        expect(sections.last, entry.$2);
        await fixtures.tap(tester, 'Mi ficha');
        expect(sections.last, 'profile');
      }
      expect(sections.length, 7);
      expect(tester.takeException(), isNull);
    },
  );
}
