import 'dart:convert';

import 'package:club_ayuwn/accounts_page.dart';
import 'package:club_ayuwn/student_registration_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response reply(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> options() => {
  'today': '2026-11-29',
  'groups': [
    {'id': 1, 'name': 'Grupo Mañana'},
  ],
  'categories': [
    {'code': 'INICIO', 'name': 'Inicio'},
  ],
  'guardians': [
    {'id': 7, 'name': 'Camila Solís Leiva'},
  ],
};
Map<String, dynamic> saved({bool code = true}) => {
  'id': 12,
  'account': {
    'id': 27,
    'username': 'julieta.fuentes',
    'role': 'student',
    'is_active': false,
    'account_state': 'pending_activation',
    'activation': code
        ? {
            'id': '11111111-1111-4111-8111-111111111111',
            'code': 'ABCD-EFGH-JKLM',
            'expires_at': '2026-12-01T12:00:00Z',
            'expires_at_display': '01/12/2026 09:00:00',
          }
        : null,
  },
};

Future<void> setupSize(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1000, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> submit(WidgetTester tester) async {
  final button = find.widgetWithText(FilledButton, 'Registrar alumna');
  await tester.ensureVisible(button);
  await tester.tap(button);
  // The form remains busy until the activation dialog is acknowledged.
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
}

Future<void> fill(WidgetTester tester) async {
  await tester.enterText(
    find.byType(TextFormField).first,
    'Julieta Fuentes Contreras',
  );
  tester
          .widget<TextFormField>(
            find.byKey(const ValueKey('student-birth-date')),
          )
          .controller!
          .text =
      '2014-06-10';
  await tap(tester, find.byKey(const ValueKey('registration-category')));
  await tap(tester, find.text('Inicio').last);
  await tap(tester, find.byType(DropdownButtonFormField<int>));
  await tap(tester, find.text('Grupo Mañana').last);
  final guardian = find.byKey(const ValueKey('registration-guardian'));
  await tester.ensureVisible(guardian);
  await tap(
    tester,
    find.descendant(of: guardian, matching: find.byType(TextField)),
  );
  await tap(tester, find.text('Camila Solís Leiva').last);
}

void main() {
  testWidgets(
    'Registrar alumna muestra su usuario y código en una sola operación',
    (tester) async {
      await setupSize(tester);
      var completed = false;
      final posts = <http.Request>[];
      final client = MockClient((r) async {
        expect(r.url.path, '/api/alumnas/registro/');
        if (r.method == 'GET') return reply(options());
        posts.add(r);
        final body = jsonDecode(r.body) as Map;
        expect(body['identity_verified'], true);
        expect(body['guardian_id'], 7);
        expect(body, isNot(contains('password')));
        return reply(saved(), 201);
      });
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: InkRipple.splashFactory),
          home: Builder(
            builder: (context) => Scaffold(
              body: TextButton(
                onPressed: () async {
                  final value = await Navigator.push<String>(
                    context,
                    MaterialPageRoute(
                      builder: (_) => StudentRegistrationPage(
                        accessToken: 'admin',
                        clientFactory: () => client,
                      ),
                    ),
                  );
                  completed = value == 'created';
                },
                child: const Text('Abrir alta'),
              ),
            ),
          ),
        ),
      );
      await tap(tester, find.text('Abrir alta'));
      await fill(tester);
      await submit(tester);
      expect(find.text('Invitación de activación'), findsOneWidget);
      expect(find.textContaining('julieta.fuentes'), findsWidgets);
      expect(posts.length, 1);
      expect(completed, false);
      await tap(tester, find.widgetWithText(FilledButton, 'Cerrar'));
      expect(completed, true);
      expect(posts.length, 1);
    },
  );

  testWidgets(
    'Cuentas y acceso permite crear alumna y vuelve a la lista de alumnas',
    (tester) async {
      await setupSize(tester);
      var created = false;
      var posts = 0;
      Future<http.Response> handle(http.Request r) async {
        if (r.url.path == '/api/accounts/')
          return reply({
            'count': created ? 1 : 0,
            'next': null,
            'previous': null,
            'results': created
                ? [
                    {
                      'id': 27,
                      'username': 'julieta.fuentes',
                      'name': 'Julieta Fuentes Contreras',
                      'role': 'student',
                      'is_active': false,
                      'can_manage_access': false,
                      'requires_activation': true,
                      'can_issue_activation': true,
                      'can_issue_recovery': false,
                    },
                  ]
                : [],
          });
        expect(r.url.path, '/api/alumnas/registro/');
        if (r.method == 'GET') return reply(options());
        created = true;
        posts++;
        return reply(saved(code: false));
      }

      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: InkRipple.splashFactory),
          home: AccountsPage(
            accessToken: 'admin',
            clientFactory: () => MockClient(handle),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tap(tester, find.byType(DropdownButtonFormField<String>));
      await tap(tester, find.text('Alumnas').last);
      await tap(tester, find.text('Crear alumna'));
      expect(find.text('Nombre completo de la alumna'), findsOneWidget);
      await fill(tester);
      await submit(tester);
      expect(find.text('Alumna y cuenta ya registradas'), findsOneWidget);
      await tap(tester, find.text('Continuar'));
      expect(find.byType(AccountsPage), findsOneWidget);
      expect(find.text('Julieta Fuentes Contreras'), findsOneWidget);
      expect(posts, 1);
    },
  );

  testWidgets(
    'Un reintento tras perder la respuesta conserva los datos y no pide otro alta',
    (tester) async {
      await setupSize(tester);
      final posts = <String>[];
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: InkRipple.splashFactory),
          home: StudentRegistrationPage(
            accessToken: 'admin',
            clientFactory: () => MockClient((r) async {
              if (r.method == 'GET') return reply(options());
              posts.add(r.body);
              if (posts.length == 1)
                throw http.ClientException('Synthetic lost response');
              return reply(saved(code: false));
            }),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await fill(tester);
      await submit(tester);
      expect(find.textContaining('No se pudo conectar'), findsOneWidget);
      await submit(tester);
      expect(posts.length, 2);
      expect(posts[0], posts[1]);
      expect(find.text('Alumna y cuenta ya registradas'), findsOneWidget);
    },
  );
}
