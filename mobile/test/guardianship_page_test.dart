import 'dart:convert';

import 'package:club_ayuwn/guardianship_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Map<String, dynamic> _link(int id, String name, {bool view = false}) => {
  'id': id,
  'guardian_name': name,
  'revision': id + 100,
  'can_view': view,
  'can_justify_absence': false,
  'can_pay': false,
};

Map<String, dynamic> _state({bool secondary = false}) => {
  'guardianship': _link(1, 'Camila Solís', view: true),
  'guardians': [
    {'id': 20, 'name': 'Patricia Maldonado'},
  ],
  'secondary_guardianships': [if (secondary) _link(2, 'Valentina Muñoz')],
  'history': [
    {
      'action_name': 'Creación',
      'guardian_name': 'Camila Solís',
      'created_at_display': '04/12/2026 12:00',
      'changes': {'can_view': true},
    },
  ],
};

http.Response _json(Object body, [int status = 200]) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Future<void> _open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: GuardianshipPage(
        studentId: 10,
        studentName: 'Emilia Rojas',
        accessToken: 'synthetic-token',
        clientFactory: () => MockClient(handler),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _selectAdditional(WidgetTester tester) async {
  await _tap(tester, find.text('Vincular otro apoderado'));
  await _tap(
    tester,
    find.widgetWithText(DropdownButtonFormField<int>, 'Apoderado adicional'),
  );
  await tester.tap(find.text('Patricia Maldonado').last);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('Muestra principal, adicional y sus facultades separadas', (
    tester,
  ) async {
    await _open(tester, (_) async => _json(_state(secondary: true)));
    expect(find.text('Apoderado principal: Camila Solís'), findsOneWidget);
    await tester.ensureVisible(find.text('Valentina Muñoz'));
    expect(find.text('Valentina Muñoz'), findsOneWidget);
    expect(find.text('Realizar pagos: No'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Vincula con autorización expresa y solo las facultades elegidas',
    (tester) async {
      Map<String, dynamic>? sent;
      await _open(tester, (request) async {
        if (request.method == 'GET') return _json(_state());
        expect(request.method, 'POST');
        expect(request.url.path, '/api/tutelas/');
        sent = jsonDecode(request.body) as Map<String, dynamic>;
        return _json({'id': 3}, 201);
      });
      await _selectAdditional(tester);
      final submit = find.widgetWithText(FilledButton, 'Vincular apoderado');
      expect(tester.widget<FilledButton>(submit).onPressed, isNull);
      await _tap(
        tester,
        find.widgetWithText(SwitchListTile, 'Consultar ficha').last,
      );
      await _tap(tester, find.byType(CheckboxListTile));
      await _tap(tester, submit);
      expect(sent, {
        'student_id': 10,
        'guardian_id': 20,
        'kind': 'secondary',
        'expected_primary_id': 1,
        'authorization_confirmed': true,
        'can_view': true,
        'can_justify_absence': false,
        'can_pay': false,
      });
      expect(find.text('Apoderado vinculado.'), findsOneWidget);
    },
  );

  testWidgets('Cancelar alta no envía solicitud ni concede permisos', (
    tester,
  ) async {
    var writes = 0;
    await _open(tester, (request) async {
      if (request.method != 'GET') writes++;
      return _json(_state());
    });
    await _selectAdditional(tester);
    await _tap(tester, find.text('Cancelar'));
    expect(writes, 0);
  });

  testWidgets('Editar adicional envía su revisión sin alterar al principal', (
    tester,
  ) async {
    Map<String, dynamic>? sent;
    await _open(tester, (request) async {
      if (request.method == 'GET') return _json(_state(secondary: true));
      expect(request.method, 'PATCH');
      expect(request.url.path, '/api/tutelas/2/');
      sent = jsonDecode(request.body) as Map<String, dynamic>;
      return http.Response('', 204);
    });
    await _tap(tester, find.text('Modificar facultades'));
    await _tap(
      tester,
      find.widgetWithText(SwitchListTile, 'Realizar pagos').last,
    );
    await _tap(
      tester,
      find.widgetWithText(FilledButton, 'Guardar facultades').last,
    );
    expect(sent, {
      'can_view': false,
      'can_justify_absence': false,
      'can_pay': true,
      'expected_revision': 102,
    });
  });

  testWidgets('Conflicto exige actualizar y no anuncia éxito', (tester) async {
    await _open(
      tester,
      (request) async => request.method == 'GET'
          ? _json(_state(secondary: true))
          : _json({'detail': 'conflict'}, 409),
    );
    await _tap(tester, find.text('Modificar facultades'));
    await _tap(
      tester,
      find.widgetWithText(FilledButton, 'Guardar facultades').last,
    );
    expect(
      find.text(
        'La tutela cambió. Actualiza la información y vuelve a intentar.',
      ),
      findsOneWidget,
    );
    expect(find.text('Facultades guardadas.'), findsNothing);
    expect(find.text('Actualizar'), findsOneWidget);
  });

  testWidgets('Revocar pide confirmación y conserva el historial al recargar', (
    tester,
  ) async {
    var revoked = false;
    await _open(tester, (request) async {
      if (request.method == 'GET') return _json(_state(secondary: !revoked));
      expect(request.method, 'POST');
      expect(request.url.path, '/api/tutelas/2/revocar/');
      revoked = true;
      return http.Response('', 204);
    });
    await _tap(tester, find.text('Revocar vínculo'));
    expect(revoked, isFalse);
    await _tap(tester, find.widgetWithText(FilledButton, 'Revocar vínculo'));
    expect(revoked, isTrue);
    expect(find.text('Valentina Muñoz'), findsNothing);
    await _tap(tester, find.text('Historial de tutelas'));
    expect(find.text('Creación · Camila Solís'), findsOneWidget);
  });

  testWidgets('Cancelar revocación deja el vínculo intacto', (tester) async {
    var writes = 0;
    await _open(tester, (request) async {
      if (request.method != 'GET') writes++;
      return _json(_state(secondary: true));
    });
    await _tap(tester, find.text('Revocar vínculo'));
    await _tap(tester, find.text('Cancelar'));
    expect(writes, 0);
    expect(find.text('Valentina Muñoz'), findsOneWidget);
  });

  testWidgets('Guardar principal mantiene su revisión y sus facultades', (
    tester,
  ) async {
    Map<String, dynamic>? sent;
    await _open(tester, (request) async {
      if (request.method == 'GET') return _json(_state());
      expect(request.url.path, '/api/tutelas/1/');
      sent = jsonDecode(request.body) as Map<String, dynamic>;
      return http.Response('', 204);
    });
    await _tap(tester, find.widgetWithText(FilledButton, 'Guardar facultades'));
    expect(sent, {
      'can_view': true,
      'can_justify_absence': false,
      'can_pay': false,
      'expected_revision': 101,
    });
  });

  testWidgets('Una denegación no expone los vínculos guardados', (
    tester,
  ) async {
    await _open(tester, (_) async => _json({'detail': 'denied'}, 403));
    expect(
      find.text('Tu cuenta no tiene permiso para gestionar tutelas.'),
      findsOneWidget,
    );
    expect(find.text('Valentina Muñoz'), findsNothing);
    expect(find.text('Vincular otro apoderado'), findsNothing);
  });
}
