import 'dart:async';
import 'dart:convert';

import 'package:club_ayuwn/account_activation_page.dart';
import 'package:club_ayuwn/recovery_code_dialog.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const username = 'rocio.mella';
const code = 'ABCD-EFGH-JKLM';
const password = 'nubes ámbar reman sobre lagos verdes';
ThemeData theme() => ThemeData(splashFactory: NoSplash.splashFactory);
Future<void> tap(WidgetTester tester, String text) async {
  final target = find.text(text);
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> openForm(
  WidgetTester tester,
  http.Client client, {
  bool recovery = true,
  ValueChanged<String?>? result,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      theme: theme(),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            child: const Text('Abrir formulario'),
            onPressed: () async {
              final value = await Navigator.push<String>(
                context,
                MaterialPageRoute(
                  builder: (_) => AccountActivationPage(
                    recovery: recovery,
                    clientFactory: () => client,
                  ),
                ),
              );
              result?.call(value);
            },
          ),
        ),
      ),
    ),
  );
  await tap(tester, 'Abrir formulario');
}

Future<void> fill(WidgetTester tester, {String confirmation = password}) async {
  final values = [username, code, password, confirmation];
  for (var i = 0; i < values.length; i++) {
    final target = find.byType(TextFormField).at(i);
    await tester.ensureVisible(target);
    await tester.pumpAndSettle();
    await tester.enterText(target, values[i]);
  }
  tester.testTextInput.hide();
  await tester.pumpAndSettle();
}

Future<void> openIssue(
  WidgetTester tester,
  RecoveryIssueCall call, {
  ValueChanged<int?>? result,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      theme: theme(),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            child: const Text('Abrir emisión'),
            onPressed: () async {
              final value = await showDialog<int>(
                context: context,
                builder: (_) => RecoveryCodeDialog(
                  name: 'Rocío Mella',
                  username: username,
                  call: call,
                ),
              );
              result?.call(value);
            },
          ),
        ),
      ),
    ),
  );
  await tap(tester, 'Abrir emisión');
}

Future<void> attest(WidgetTester tester) async {
  await tester.ensureVisible(find.byType(CheckboxListTile));
  await tester.tap(find.byType(CheckboxListTile));
  await tester.pumpAndSettle();
}

Map<String, dynamic> issued(
  Map<String, Object> body, {
  String? clearCode = code,
  String user = username,
}) => {
  'recovery': {
    'id': body['request_id'],
    'username': user,
    'code': clearCode,
    'expires_at_display': '25/11/2026 12:30:00',
    'ttl_minutes': 30,
    'max_attempts': 5,
  },
};

void main() {
  testWidgets(
    'Administración exige verificación de identidad y muestra el código emitido',
    (tester) async {
      final calls = <Map<String, Object>>[];
      await openIssue(tester, (body) async {
        calls.add(Map.from(body));
        return issued(body);
      });
      await tap(tester, 'Generar código');
      expect(calls, isEmpty);
      expect(
        find.textContaining('Primero verifica la identidad'),
        findsOneWidget,
      );
      await attest(tester);
      await tap(tester, 'Generar código');
      expect(
        calls.single.keys,
        unorderedEquals(['request_id', 'identity_verified']),
      );
      expect(calls.single['identity_verified'], isTrue);
      expect(find.text(code), findsOneWidget);
      expect(find.textContaining('Caduca:'), findsOneWidget);
    },
  );
  testWidgets(
    'La emisión incierta conserva UUID y reemitir requiere una acción explícita',
    (tester) async {
      final calls = <Map<String, Object>>[];
      await openIssue(tester, (body) async {
        calls.add(Map.from(body));
        if (calls.length == 1) throw TimeoutException('simulado');
        return issued(body, clearCode: calls.length == 2 ? null : code);
      });
      await attest(tester);
      await tap(tester, 'Generar código');
      expect(find.textContaining('No se confirmó la emisión'), findsOneWidget);
      await tap(tester, 'Generar código');
      expect(calls[0], calls[1]);
      expect(
        find.textContaining('No se puede recuperar su contenido'),
        findsOneWidget,
      );
      expect(find.text(code), findsNothing);
      await tap(tester, 'Generar otro código e invalidar el anterior');
      await attest(tester);
      await tap(tester, 'Generar código');
      expect(calls[2]['request_id'], isNot(calls[1]['request_id']));
      expect(find.text(code), findsOneWidget);
    },
  );
  testWidgets('Una denegación administrativa cierra sin mostrar códigos', (
    tester,
  ) async {
    int? result;
    await openIssue(tester, (body) async {
      throw const RecoveryIssueFailure(403);
    }, result: (value) => result = value);
    await attest(tester);
    await tap(tester, 'Generar código');
    expect(result, 403);
    expect(find.text(code), findsNothing);
  });
  testWidgets('Una respuesta de otra cuenta no expone su código', (
    tester,
  ) async {
    await openIssue(tester, (body) async => issued(body, user: 'otra.persona'));
    await attest(tester);
    await tap(tester, 'Generar código');
    expect(find.text(code), findsNothing);
    expect(find.textContaining('No se confirmó la emisión'), findsOneWidget);
  });
  testWidgets(
    'Exige contraseñas coincidentes antes de enviar la recuperación',
    (tester) async {
      var calls = 0;
      await openForm(
        tester,
        MockClient((request) async {
          calls++;
          return http.Response('{}', 400);
        }),
      );
      await fill(tester, confirmation: 'otra frase larga para comprobar');
      await tap(tester, 'Actualizar contraseña');
      expect(calls, 0);
      expect(find.text('Las contraseñas no coinciden.'), findsOneWidget);
    },
  );
  testWidgets('Recupera sin sesión automática y limpia los campos al salir', (
    tester,
  ) async {
    final requests = <http.Request>[];
    String? result;
    await openForm(
      tester,
      MockClient((request) async {
        requests.add(request);
        return http.Response(
          jsonEncode({
            'status': 'completed',
            'detail': 'Contraseña actualizada.',
          }),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }),
      result: (value) => result = value,
    );
    await fill(tester);
    await tap(tester, 'Actualizar contraseña');
    expect(result, username);
    expect(requests.length, 1);
    expect(requests.single.url.path, '/api/auth/recover/');
    expect(requests.single.headers.containsKey('Authorization'), isFalse);
    expect(jsonDecode(requests.single.body), {
      'username': username,
      'code': code,
      'new_password': password,
    });
    await tap(tester, 'Abrir formulario');
    for (final field in tester.widgetList<TextFormField>(
      find.byType(TextFormField),
    )) {
      expect(field.controller!.text, isEmpty);
    }
  });
  testWidgets('Muestra la política de contraseña rechazada por el servidor', (
    tester,
  ) async {
    await openForm(
      tester,
      MockClient(
        (request) async => http.Response(
          jsonEncode({
            'new_password': ['Evita tu nombre.'],
          }),
          400,
        ),
      ),
    );
    await fill(tester);
    await tap(tester, 'Actualizar contraseña');
    expect(find.text('Evita tu nombre.'), findsOneWidget);
    expect(find.byType(TextFormField), findsNWidgets(4));
  });
  testWidgets('Un timeout no anuncia éxito ni reintenta automáticamente', (
    tester,
  ) async {
    var calls = 0;
    String? result;
    await openForm(
      tester,
      MockClient((request) async {
        calls++;
        throw TimeoutException('simulado');
      }),
      result: (value) => result = value,
    );
    await fill(tester);
    await tap(tester, 'Actualizar contraseña');
    expect(calls, 1);
    expect(result, isNull);
    expect(find.textContaining('comprobar el cambio'), findsOneWidget);
  });
  testWidgets('No acepta un éxito sin estado completed', (tester) async {
    String? result;
    await openForm(
      tester,
      MockClient(
        (request) async => http.Response(jsonEncode({'detail': 'ok'}), 200),
      ),
      result: (value) => result = value,
    );
    await fill(tester);
    await tap(tester, 'Actualizar contraseña');
    expect(result, isNull);
    expect(
      find.text('La respuesta del servidor no es válida.'),
      findsOneWidget,
    );
  });
  testWidgets('La primera activación mantiene su ruta independiente', (
    tester,
  ) async {
    String? path, result;
    await openForm(
      tester,
      MockClient((request) async {
        path = request.url.path;
        return http.Response(jsonEncode({'detail': 'Cuenta activada.'}), 200);
      }),
      recovery: false,
      result: (value) => result = value,
    );
    await fill(tester);
    await tap(tester, 'Activar mi cuenta');
    expect(path, '/api/auth/activate/');
    expect(result, username);
  });
}
