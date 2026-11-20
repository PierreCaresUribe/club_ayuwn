import 'dart:convert';

import 'package:club_ayuwn/notices_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _token = 'test-only-notice-token';
const _id = '10000000-0000-4000-8000-000000000001';
Map<String, Object?> _notice({
  String title = 'Actividad del sábado',
  bool canWithdraw = false,
}) => {
  'id': _id,
  'title': title,
  'body': 'Información de prueba sobre la actividad.',
  'scope': 'general',
  'group_id': null,
  'group_name': null,
  'author_name': 'Natalia Ferrada',
  'created_at': '2026-11-19T16:00:00Z',
  'created_at_display': '19/11/2026 13:00:00',
  'can_withdraw': canWithdraw,
};

// Match Django's UTF-8 wire bytes, including titles and names with accents.
http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Future<void> _pump(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  tester.view.physicalSize = const Size(1000, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: NoticesPage(
        accessToken: _token,
        clientFactory: () => MockClient((request) async {
          expect(request.followRedirects, isFalse);
          expect(request.headers['Authorization'], 'Bearer $_token');
          return handler(request);
        }),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Object _options(bool publisher) => {
  'can_publish': publisher,
  'can_publish_general': publisher,
  'groups': publisher
      ? [
          {'id': 1, 'name': 'Grupo Mañana'},
        ]
      : [],
};
Object _feed(List<Object> results) => {
  'count': results.length,
  'next': null,
  'results': results,
};

void main() {
  testWidgets(
    'Consulta avisos y revalida el detalle; apoderada no ve publicar',
    (tester) async {
      var details = 0;
      await _pump(tester, (request) async {
        if (request.url.path.endsWith('/opciones/'))
          return _json(_options(false));
        if (request.url.path == '/api/avisos/$_id/') {
          details++;
          return _json(_notice());
        }
        return _json(_feed([_notice()]));
      });
      expect(find.text('Actividad del sábado'), findsOneWidget);
      expect(find.byTooltip('Publicar aviso'), findsNothing);
      await tester.tap(find.text('Actividad del sábado'));
      await tester.pumpAndSettle();
      expect(details, 1);
      expect(
        find.text('Información de prueba sobre la actividad.'),
        findsOneWidget,
      );
      expect(find.textContaining('19/11/2026 13:00:00'), findsWidgets);
      expect(find.byType(LinearProgressIndicator), findsNothing);
      expect(find.byKey(const ValueKey('withdraw-notice')), findsNothing);
      await tester.tap(find.text('Cerrar'));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.text('Actividad del sábado'), findsOneWidget);
      await tester.tap(find.text('Actividad del sábado'));
      await tester.pumpAndSettle();
      expect(details, 2);
      expect(find.byType(LinearProgressIndicator), findsNothing);
    },
  );

  testWidgets('Publica un aviso general y actualiza la bandeja', (
    tester,
  ) async {
    Map<String, dynamic>? sent;
    await _pump(tester, (request) async {
      if (request.method == 'POST') {
        sent = jsonDecode(request.body) as Map<String, dynamic>;
        return _json({
          ..._notice(title: sent!['title'] as String),
          'body': sent!['body'],
        }, 201);
      }
      if (request.url.path.endsWith('/opciones/')) return _json(_options(true));
      return _json(
        _feed(sent == null ? [] : [_notice(title: sent!['title'] as String)]),
      );
    });
    await tester.tap(find.byTooltip('Publicar aviso'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const ValueKey('notice-title')),
      'Nueva actividad del club',
    );
    await tester.enterText(
      find.byKey(const ValueKey('notice-body')),
      'Recuerden llevar agua.',
    );
    await tester.ensureVisible(find.text('Publicar'));
    await tester.tap(find.text('Publicar'));
    await tester.pumpAndSettle();
    expect(sent!['scope'], 'general');
    expect(sent!.containsKey('group_id'), isFalse);
    expect(sent!['request_id'], matches(RegExp(r'^[0-9a-f-]{36}$')));
    expect(find.text('Aviso publicado.'), findsOneWidget);
    expect(find.text('Nueva actividad del club'), findsOneWidget);
  });

  testWidgets(
    'Reintenta el mismo envío tras perder conexión sin cambiar su identificador',
    (tester) async {
      final sent = <String>[];
      await _pump(tester, (request) async {
        if (request.method == 'POST') {
          sent.add(request.body);
          if (sent.length == 1)
            throw http.ClientException('Simulated connection loss');
          return _json(_notice(), 201);
        }
        if (request.url.path.endsWith('/opciones/'))
          return _json(_options(true));
        return _json(_feed(sent.length < 2 ? [] : [_notice()]));
      });
      await tester.tap(find.byTooltip('Publicar aviso'));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byKey(const ValueKey('notice-title')),
        'Actividad del sábado',
      );
      await tester.enterText(
        find.byKey(const ValueKey('notice-body')),
        'Mensaje de prueba.',
      );
      await tester.ensureVisible(find.text('Publicar'));
      await tester.tap(find.text('Publicar'));
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<TextFormField>(find.byKey(const ValueKey('notice-title')))
            .enabled,
        isFalse,
      );
      expect(find.text('Aviso publicado.'), findsNothing);
      await tester.ensureVisible(find.text('Reintentar publicación'));
      await tester.tap(find.text('Reintentar publicación'));
      await tester.pumpAndSettle();
      expect(sent.length, 2);
      expect(sent[0], sent[1]);
      expect(find.text('Aviso publicado.'), findsOneWidget);
    },
  );

  testWidgets(
    'Una denegación nueva no muestra el detalle guardado de la lista',
    (tester) async {
      await _pump(tester, (request) async {
        if (request.url.path.endsWith('/opciones/'))
          return _json(_options(false));
        if (request.url.path == '/api/avisos/$_id/')
          return _json({'detail': 'Denied'}, 403);
        return _json(_feed([_notice()]));
      });
      await tester.tap(find.text('Actividad del sábado'));
      await tester.pumpAndSettle();
      expect(
        find.text('Información de prueba sobre la actividad.'),
        findsNothing,
      );
      expect(find.text('Actividad del sábado'), findsNothing);
      expect(find.textContaining('Tu cuenta no tiene permiso'), findsOneWidget);
    },
  );

  testWidgets(
    'Una sesión vencida vuelve a la pantalla anterior indicando expiración',
    (tester) async {
      bool? expired;
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: InkRipple.splashFactory),
          home: Builder(
            builder: (context) => Scaffold(
              body: TextButton(
                child: const Text('Abrir avisos'),
                onPressed: () async {
                  expired = await Navigator.of(context).push<bool>(
                    MaterialPageRoute(
                      builder: (_) => NoticesPage(
                        accessToken: _token,
                        clientFactory: () => MockClient(
                          (_) async => _json({'detail': 'Expired'}, 401),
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
      await tester.tap(find.text('Abrir avisos'));
      await tester.pumpAndSettle();
      expect(expired, isTrue);
      expect(find.text('Abrir avisos'), findsOneWidget);
    },
  );

  testWidgets(
    'Un fallo del servidor se muestra como error y no como bandeja vacía',
    (tester) async {
      await _pump(tester, (request) async {
        if (request.url.path.endsWith('/opciones/'))
          return _json(_options(true));
        return _json({'detail': 'Unavailable'}, 503);
      });
      expect(find.text('Todavía no hay avisos para tu cuenta.'), findsNothing);
      expect(
        find.text('Pulsa actualizar para volver a intentar.'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'Retirar pide confirmación y quita el aviso tras respuesta del servidor',
    (tester) async {
      var removed = false;
      String? savedReason;
      await _pump(tester, (request) async {
        if (request.url.path.endsWith('/retirar/')) {
          expect(request.method, 'POST');
          savedReason = (jsonDecode(request.body) as Map)['reason'] as String;
          removed = true;
          return http.Response('', 204);
        }
        if (request.url.path.endsWith('/opciones/'))
          return _json(_options(true));
        if (request.url.path == '/api/avisos/$_id/')
          return _json(_notice(canWithdraw: true));
        return _json(_feed(removed ? [] : [_notice(canWithdraw: true)]));
      });
      await tester.tap(find.text('Actividad del sábado'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Destinatarios: General'), findsWidgets);
      await tester.tap(find.byKey(const ValueKey('withdraw-notice')));
      await tester.pumpAndSettle();
      expect(removed, isFalse);
      await tester.enterText(
        find.byKey(const ValueKey('notice-withdrawal-reason')),
        'Publicación por error',
      );
      await tester.tap(find.byKey(const ValueKey('confirm-withdraw-notice')));
      await tester.pumpAndSettle();
      expect(removed, isTrue);
      expect(savedReason, 'Publicación por error');
      expect(find.text('Actividad del sábado'), findsNothing);
      expect(find.text('Aviso retirado.'), findsOneWidget);
    },
  );

  testWidgets('Cancelar el retiro no envía la solicitud ni cambia la bandeja', (
    tester,
  ) async {
    var commands = 0;
    await _pump(tester, (request) async {
      if (request.method == 'POST') {
        commands++;
        return http.Response('', 204);
      }
      if (request.url.path.endsWith('/opciones/')) return _json(_options(true));
      if (request.url.path == '/api/avisos/$_id/')
        return _json(_notice(canWithdraw: true));
      return _json(_feed([_notice(canWithdraw: true)]));
    });
    await tester.tap(find.text('Actividad del sábado'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('withdraw-notice')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(commands, 0);
    expect(find.text('Actividad del sábado'), findsOneWidget);
    expect(find.text('Aviso retirado.'), findsNothing);
  });

  testWidgets(
    'Un retiro denegado por el servidor no se presenta como exitoso',
    (tester) async {
      await _pump(tester, (request) async {
        if (request.url.path.endsWith('/retirar/'))
          return _json({'detail': 'Denied'}, 403);
        if (request.url.path.endsWith('/opciones/'))
          return _json(_options(true));
        if (request.url.path == '/api/avisos/$_id/')
          return _json(_notice(canWithdraw: true));
        return _json(_feed([_notice(canWithdraw: true)]));
      });
      await tester.tap(find.text('Actividad del sábado'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('withdraw-notice')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('confirm-withdraw-notice')));
      await tester.pumpAndSettle();
      expect(find.text('Aviso retirado.'), findsNothing);
      expect(find.textContaining('Tu cuenta no tiene permiso'), findsOneWidget);
    },
  );
}
