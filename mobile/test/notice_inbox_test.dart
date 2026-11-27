import 'dart:async';
import 'dart:convert';

import 'package:club_ayuwn/club_shell.dart';
import 'package:club_ayuwn/firebase_notice_events.dart';
import 'package:club_ayuwn/main.dart';
import 'package:club_ayuwn/notice_inbox_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const delivery = '10000000-0000-4000-8000-000000000001';
const noticeId = '20000000-0000-4000-8000-000000000002';
http.Response json(Object value, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(value)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

class Events implements NoticeEvents {
  final incoming = StreamController<void>.broadcast(sync: true);
  final tapped = StreamController<NoticeOpening>.broadcast(sync: true);
  NoticeOpening? initial;
  @override
  Stream<void> get foreground => incoming.stream;
  @override
  Stream<NoticeOpening> get openings => tapped.stream;
  @override
  Future<NoticeOpening?> initialOpening() async => initial;
  Future<void> close() async {
    await incoming.close();
    await tapped.close();
  }
}

Future<void> flush() => Future<void>.delayed(Duration.zero);

void main() {
  test('La referencia externa es solo UUID tipado; no admite URL ni desafío de registro', () {
    expect(
      parseNoticeOpening({'type': 'club_notice', 'delivery_id': delivery})
          ?.deliveryId,
      delivery,
    );
    expect(
      parseNoticeOpening({'type': 'device_binding', 'delivery_id': delivery}),
      isNull,
    );
    expect(
      parseNoticeOpening({
        'type': 'club_notice',
        'delivery_id': 'https://otro.sitio',
      }),
      isNull,
    );
    expect(
      parseNoticeOpening({}, legacyNotification: true)?.deliveryId,
      isNull,
    );
    expect(parseNoticeOpening({}, legacyNotification: true), isNotNull);
  });

  test('Consulta contador con JWT y rechaza redirecciones; salir borra estado privado', () async {
    final inbox = NoticeInboxController(
      pollInterval: Duration.zero,
      clientFactory: () => MockClient((request) async {
        expect(request.method, 'GET');
        expect(request.url.path, '/api/avisos/no-leidos/');
        expect(request.followRedirects, isFalse);
        expect(request.headers['Authorization'], 'Bearer cuenta-a');
        return json({'unread_count': 3});
      }),
    );
    inbox.attachSession('cuenta-a');
    await flush();
    expect(inbox.unreadCount, 3);
    inbox.detach();
    expect(inbox.unreadCount, isNull);
    inbox.dispose();
  });

  test('Respuesta tardía de otra cuenta no restaura su contador', () async {
    final old = Completer<http.Response>();
    final inbox = NoticeInboxController(
      pollInterval: Duration.zero,
      clientFactory: () => MockClient(
        (request) async => request.headers['Authorization'] == 'Bearer anterior'
            ? old.future
            : json({'unread_count': 1}),
      ),
    );
    inbox.attachSession('anterior');
    await flush();
    inbox.attachSession('nueva');
    await flush();
    expect(inbox.unreadCount, 1);
    old.complete(json({'unread_count': 99}));
    await flush();
    expect(inbox.unreadCount, 1);
    inbox.dispose();
  });

  test('Un 401 conserva destino pendiente y exige autenticación; salida explícita lo limpia', () async {
    var expired = 0;
    final inbox = NoticeInboxController(
      pollInterval: Duration.zero,
      onExpired: () => expired++,
      clientFactory: () => MockClient((_) async => http.Response('', 401)),
    );
    inbox.requestOpening(const NoticeOpening(delivery));
    inbox.attachSession('vencida');
    await flush();
    expect(expired, 1);
    expect(inbox.unreadCount, isNull);
    expect(inbox.opening?.deliveryId, delivery);
    inbox.detach();
    expect(inbox.opening, isNull);
    inbox.dispose();
  });

  test(
    'Error o contador inválido se tratan como desconocido y no como cero',
    () async {
      for (final response in [
        http.Response('', 503),
        json({'unread_count': -1}),
        json({'unread_count': true}),
      ]) {
        final inbox = NoticeInboxController(
          pollInterval: Duration.zero,
          clientFactory: () => MockClient((_) async => response),
        );
        inbox.attachSession('prueba');
        await flush();
        expect(inbox.unreadCount, isNull);
        inbox.dispose();
      }
    },
  );

  test('En segundo plano no consulta; al volver revalida', () async {
    var calls = 0;
    final inbox = NoticeInboxController(
      pollInterval: Duration.zero,
      clientFactory: () => MockClient((_) async {
        calls++;
        return json({'unread_count': calls});
      }),
    );
    inbox.setActive(false);
    inbox.attachSession('prueba');
    await flush();
    expect(calls, 0);
    inbox.setActive(true);
    await flush();
    expect(calls, 1);
    inbox.dispose();
  });

  testWidgets(
    'El contador aparece en navegación móvil y se oculta al llegar a cero',
    (tester) async {
      var count = 4;
      final inbox = NoticeInboxController(
        pollInterval: Duration.zero,
        clientFactory: () =>
            MockClient((_) async => json({'unread_count': count})),
      );
      inbox.attachSession('prueba');
      await tester.pumpWidget(
        MaterialApp(
          home: ClubShell(
            role: 'guardian',
            inbox: inbox,
            buildModule: (_) => const Scaffold(body: Text('Módulo autorizado')),
            onLogout: () {},
            onSessionExpired: () {},
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey('club-bottom-navigation')),
        findsOneWidget,
      );
      expect(
        tester
            .widgetList<Badge>(find.byType(Badge))
            .where((b) => b.isLabelVisible)
            .length,
        2,
      );
      count = 0;
      unawaited(inbox.refresh());
      await tester.pumpAndSettle();
      expect(
        tester
            .widgetList<Badge>(find.byType(Badge))
            .where((b) => b.isLabelVisible),
        isEmpty,
      );
      await tester.pumpWidget(const SizedBox());
      inbox.dispose();
    },
  );

  testWidgets('Pulsar una notificación abierta cambia directamente a Avisos', (
    tester,
  ) async {
    final inbox = NoticeInboxController(pollInterval: Duration.zero);
    await tester.pumpWidget(
      MaterialApp(
        home: ClubShell(
          role: 'guardian',
          inbox: inbox,
          buildModule: (module) =>
              Scaffold(body: Text('Destino ${module.name}')),
          onLogout: () {},
          onSessionExpired: () {},
        ),
      ),
    );
    await tester.pumpAndSettle();
    inbox.requestOpening(const NoticeOpening(delivery));
    await tester.pumpAndSettle();
    expect(find.text('Destino notices'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    inbox.dispose();
  });

  testWidgets(
    'Arranque desde notificación exige login y abre el aviso concreto; verlo confirma lectura',
    (tester) async {
      final events = Events()..initial = const NoticeOpening(delivery);
      var reads = 0, resolved = 0;
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: NoSplash.splashFactory),
          home: LoginPage(
            noticeEvents: events,
            noticePollInterval: Duration.zero,
            clientFactory: () => MockClient((request) async {
              if (request.url.path == '/api/auth/login/')
                return json({'access': 'sesion-prueba', 'role': 'guardian'});
              if (request.url.path == '/api/avisos/no-leidos/')
                return json({'unread_count': reads == 0 ? 1 : 0});
              if (request.url.path == '/api/avisos/opciones/')
                return json({
                  'can_publish': false,
                  'can_publish_general': false,
                  'groups': [],
                });
              if (request.url.path == '/api/avisos/$noticeId/leer/') {
                expect(request.method, 'POST');
                expect(jsonDecode(request.body), isEmpty);
                reads++;
                return json({'id': noticeId, 'is_read': true});
              }
              final notice = {
                'id': noticeId,
                'title': 'Entrenamiento cancelado',
                'body': 'Detalle autorizado desde el servidor',
                'scope': 'general',
                'group_name': null,
                'author_name': 'Administración',
                'created_at': '2026-11-27T12:00:00Z',
                'created_at_display': '27/11/2026 09:00:00',
                'is_read': reads > 0,
              };
              if (request.url.path == '/api/avisos/notificaciones/$delivery/') {
                resolved++;
                return json(notice);
              }
              if (request.url.path == '/api/avisos/')
                return json({
                  'count': 1,
                  'next': null,
                  'results': [notice],
                });
              return http.Response('', 404);
            }),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('Inicia sesión para consultar el aviso.'),
        findsOneWidget,
      );
      expect(resolved, 0);
      await tester.enterText(find.byType(TextFormField).at(0), 'camila.solis');
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'frase ficticia para la prueba',
      );
      await tester.tap(find.text('Iniciar sesión'));
      await tester.pumpAndSettle();
      expect(resolved, 1);
      expect(reads, 1);
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(find.text('Detalle autorizado desde el servidor'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      await events.close();
    },
  );

  testWidgets(
    'Mensaje en primer plano actualiza el distintivo sin navegar ni pedir permiso otra vez',
    (tester) async {
      final events = Events();
      var count = 0;
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: NoSplash.splashFactory),
          home: LoginPage(
            noticeEvents: events,
            noticePollInterval: Duration.zero,
            clientFactory: () => MockClient((request) async {
              if (request.url.path == '/api/auth/login/')
                return json({'access': 'token', 'role': 'guardian'});
              if (request.url.path == '/api/avisos/no-leidos/')
                return json({'unread_count': count});
              return http.Response('', 404);
            }),
          ),
        ),
      );
      await tester.enterText(find.byType(TextFormField).at(0), 'camila.solis');
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'frase ficticia',
      );
      await tester.tap(find.text('Iniciar sesión'));
      await tester.pumpAndSettle();
      count = 2;
      events.incoming.add(null);
      await tester.pumpAndSettle();
      expect(find.text('Tu club, en un solo lugar'), findsOneWidget);
      expect(
        tester
            .widgetList<Badge>(find.byType(Badge))
            .where((b) => b.isLabelVisible)
            .length,
        2,
      );
      await tester.pumpWidget(const SizedBox());
      await events.close();
    },
  );
}
