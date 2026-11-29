import 'dart:async';
import 'dart:convert';

import 'package:club_ayuwn/main.dart';
import 'package:club_ayuwn/student_account_page.dart';
import 'package:club_ayuwn/student_portal_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response utf8Response(String body, int status) => http.Response.bytes(
  utf8.encode(body),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Map<String, dynamic> data(
  String section, {
  List<Map<String, dynamic>> rows = const [],
  int? next,
}) => {
  'student': {
    'display_name': 'Antonia Rojas Solís',
    'group_name': 'Grupo Mañana',
    'category_name': 'Intermedio',
  },
  'section': section,
  'count': rows.length,
  'next_page': next,
  'previous_page': null,
  'results': rows,
  'period_note': section == 'schedule' ? 'Próximos 90 días.' : '',
};

Widget app(Widget page) => MaterialApp(
  theme: ThemeData(splashFactory: InkRipple.splashFactory),
  home: page,
);

void main() {
  testWidgets(
    'La alumna consulta ficha horarios notas y avisos solo mediante GET',
    (tester) async {
      final requests = <http.Request>[];
      await tester.pumpWidget(
        app(
          StudentPortalPage(
            accessToken: 'fake-pupil-token',
            onLogout: () {},
            onSessionExpired: () {},
            clientFactory: () => MockClient((r) async {
              requests.add(r);
              expect(r.method, 'GET');
              expect(r.followRedirects, isFalse);
              expect(r.headers['Authorization'], 'Bearer fake-pupil-token');
              expect(r.url.path, '/api/alumna/mi-informacion/');
              expect(r.url.queryParameters.keys.toSet(), {'section', 'page'});
              final section = r.url.queryParameters['section']!;
              return utf8Response(
                jsonEncode(
                  data(
                    section,
                    rows: section == 'profile'
                        ? []
                        : [
                            {
                              'title': section == 'schedule'
                                  ? 'Clase de mañana'
                                  : section == 'evaluations'
                                  ? 'Equilibrio'
                                  : 'Aviso del club',
                              'detail': 'Información propia',
                              if (section == 'evaluations') 'grade': '6.0',
                              if (section == 'notices')
                                'body': 'Recuerden llevar agua.',
                            },
                          ],
                  ),
                ),
                200,
              );
            }),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Antonia Rojas Solís'), findsOneWidget);
      expect(find.text('Categoría: Intermedio'), findsOneWidget);
      await tester.tap(find.text('Horarios'));
      await tester.pumpAndSettle();
      expect(find.text('Clase de mañana'), findsOneWidget);
      await tester.tap(find.text('Notas'));
      await tester.pumpAndSettle();
      expect(find.text('Nota: 6.0'), findsOneWidget);
      await tester.tap(find.text('Avisos'));
      await tester.pumpAndSettle();
      expect(find.text('Recuerden llevar agua.'), findsOneWidget);
      expect(requests.length, 4);
      expect(find.byType(TextFormField), findsNothing);
      for (final label in [
        'Guardar cambios',
        'Pagar',
        'Publicar aviso',
        'Registrar ausencia',
      ]) {
        expect(find.text(label), findsNothing);
      }
    },
  );

  testWidgets(
    'Una respuesta tardía de notas no reemplaza los avisos actuales',
    (tester) async {
      final delayed = Completer<http.Response>();
      await tester.pumpWidget(
        app(
          StudentPortalPage(
            accessToken: 'token',
            onLogout: () {},
            onSessionExpired: () {},
            clientFactory: () => MockClient((r) async {
              final section = r.url.queryParameters['section']!;
              if (section == 'evaluations') return delayed.future;
              return utf8Response(
                jsonEncode(
                  data(
                    section,
                    rows: section == 'notices'
                        ? [
                            {
                              'title': 'Aviso actual',
                              'detail': 'Administración',
                            },
                          ]
                        : [],
                  ),
                ),
                200,
              );
            }),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Notas'));
      await tester.pump();
      await tester.tap(find.text('Avisos'));
      await tester.pumpAndSettle();
      delayed.complete(
        utf8Response(
          jsonEncode(
            data(
              'evaluations',
              rows: [
                {'title': 'Nota antigua', 'detail': 'Propia', 'grade': '2.0'},
              ],
            ),
          ),
          200,
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Aviso actual'), findsOneWidget);
      expect(find.text('Nota antigua'), findsNothing);
    },
  );

  for (final status in [401, 403]) {
    testWidgets('Una denegación $status elimina el portal y vuelve al login', (
      tester,
    ) async {
      final active = ValueNotifier(true);
      addTearDown(active.dispose);
      await tester.pumpWidget(
        app(
          ValueListenableBuilder<bool>(
            valueListenable: active,
            builder: (_, value, child) => value
                ? StudentPortalPage(
                    accessToken: 'token',
                    onLogout: () {},
                    onSessionExpired: () => active.value = false,
                    clientFactory: () =>
                        MockClient((r) async => utf8Response('{}', status)),
                  )
                : const Text('Inicia sesión'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Inicia sesión'), findsOneWidget);
      expect(find.text('Antonia Rojas Solís'), findsNothing);
    });
  }

  testWidgets(
    'Un error de red no muestra las notas anteriores ni una lista vacía',
    (tester) async {
      await tester.pumpWidget(
        app(
          StudentPortalPage(
            accessToken: 'token',
            onLogout: () {},
            onSessionExpired: () {},
            clientFactory: () => MockClient((r) async {
              if (r.url.queryParameters['section'] == 'notices')
                throw http.ClientException('synthetic');
              return utf8Response(
                jsonEncode(
                  data(
                    r.url.queryParameters['section']!,
                    rows: r.url.queryParameters['section'] == 'evaluations'
                        ? [
                            {
                              'title': 'Equilibrio privado',
                              'detail': 'Propio',
                              'grade': '5.5',
                            },
                          ]
                        : [],
                  ),
                ),
                200,
              );
            }),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Notas'));
      await tester.pumpAndSettle();
      expect(find.text('Equilibrio privado'), findsOneWidget);
      await tester.tap(find.text('Avisos'));
      await tester.pumpAndSettle();
      expect(find.text('Equilibrio privado'), findsNothing);
      expect(find.textContaining('No se pudo conectar'), findsOneWidget);
      expect(
        find.text('No hay registros disponibles en esta sección.'),
        findsNothing,
      );
    },
  );

  testWidgets(
    'Crear cuenta exige verificación y reintenta con el mismo identificador',
    (tester) async {
      final posts = <Map<String, dynamic>>[];
      var created = false;
      await tester.pumpWidget(
        app(
          StudentAccountPage(
            accessToken: 'admin',
            studentId: 7,
            clientFactory: () => MockClient((r) async {
              expect(r.url.path, '/api/alumnas/7/cuenta/');
              if (r.method == 'GET')
                return utf8Response(
                  jsonEncode({
                    'student_name': 'Antonia Rojas Solís',
                    'can_create': !created,
                    'account': created
                        ? {
                            'username': 'antonia.rojas',
                            'state': 'pending_activation',
                          }
                        : null,
                  }),
                  200,
                );
              posts.add(jsonDecode(r.body) as Map<String, dynamic>);
              if (posts.length == 1)
                throw http.ClientException('Response lost');
              created = true;
              return utf8Response(
                jsonEncode({
                  'username': 'antonia.rojas',
                  'role': 'student',
                  'activation': null,
                }),
                200,
              );
            }),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<FilledButton>(
              find.widgetWithText(FilledButton, 'Crear cuenta y código'),
            )
            .onPressed,
        isNull,
      );
      await tester.tap(find.byType(CheckboxListTile));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Crear cuenta y código'));
      await tester.pumpAndSettle();
      expect(find.textContaining('No se pudo confirmar'), findsOneWidget);
      await tester.tap(find.text('Crear cuenta y código'));
      await tester.pumpAndSettle();
      expect(posts.length, 2);
      expect(posts[0], posts[1]);
      expect(posts[0].keys.toSet(), {'request_id', 'identity_verified'});
      expect(find.text('Usuario: antonia.rojas'), findsOneWidget);
      expect(find.text('Crear cuenta y código'), findsNothing);
      expect(find.byType(TextFormField), findsNothing);
    },
  );

  testWidgets('Una cuenta ya vinculada no ofrece crear una cuenta nueva', (
    tester,
  ) async {
    await tester.pumpWidget(
      app(
        StudentAccountPage(
          accessToken: 'admin',
          studentId: 7,
          clientFactory: () => MockClient((r) async {
            expect(r.method, 'GET');
            return utf8Response(
              jsonEncode({
                'student_name': 'Antonia Rojas Solís',
                'can_create': false,
                'account': {'username': 'antonia.rojas', 'state': 'active'},
              }),
              200,
            );
          }),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Activa'), findsOneWidget);
    expect(find.text('Crear cuenta y código'), findsNothing);
  });

  testWidgets(
    'Login de alumna abre su portal sin registrar notificaciones ni consultar listas',
    (tester) async {
      tester.view.physicalSize = const Size(1000, 1400);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final paths = <String>[];
      await tester.pumpWidget(
        app(
          LoginPage(
            noticePollInterval: Duration.zero,
            clientFactory: () => MockClient((r) async {
              paths.add(r.url.path);
              if (r.url.path == '/api/auth/login/')
                return utf8Response(
                  jsonEncode({
                    'access': 'synthetic-student-token',
                    'role': 'student',
                  }),
                  200,
                );
              expect(r.url.path, '/api/alumna/mi-informacion/');
              expect(r.method, 'GET');
              return utf8Response(
                jsonEncode(data(r.url.queryParameters['section']!)),
                200,
              );
            }),
          ),
        ),
      );
      await tester.enterText(find.byType(TextFormField).at(0), 'antonia.rojas');
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'synthetic password for test',
      );
      await tester.tap(find.widgetWithText(FilledButton, 'Iniciar sesión'));
      await tester.pumpAndSettle();
      expect(find.byType(StudentPortalPage), findsOneWidget);
      expect(paths, ['/api/auth/login/', '/api/alumna/mi-informacion/']);
      expect(find.text('Finanzas'), findsNothing);
      expect(find.text('Mis cobros'), findsNothing);
    },
  );
}
