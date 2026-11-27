import 'dart:convert';

import 'package:club_ayuwn/student_edit_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> _open(
  WidgetTester tester,
  List<Map<String, dynamic>> writes,
) async {
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: StudentEditPage(
        accessToken: 'synthetic-group-token',
        studentId: 1,
        clientFactory: () => MockClient((request) async {
          expect(request.followRedirects, isFalse);
          expect(
            request.headers['Authorization'],
            'Bearer synthetic-group-token',
          );
          expect(request.url.path, '/api/alumnas/1/');
          if (request.method == 'GET') {
            return _json({
              'display_name': 'Emilia Rojas Solís',
              'group_id': 1,
              'revision': 0,
              'groups': [
                {'id': 1, 'name': 'Grupo Mañana'},
                {'id': 2, 'name': 'Grupo Tarde'},
              ],
              'category_name': 'Intermedio',
              'can_assign_initial_category': false,
              'today': '2026-11-20',
              'profile': {
                'birth_date': '2014-06-10',
                'contact_phone': '+56900000000',
                'address': '',
                'run': null,
              },
              'current_enrollment': {
                'id': '00000000-0000-4000-8000-000000000001',
                'status_name': 'Habilitada',
                'starts_at_display': '20/11/2026 18:00:00',
              },
              'is_withdrawn': false,
              'can_withdraw_enrollment': false,
            });
          }
          expect(request.method, 'PATCH');
          writes.add(jsonDecode(request.body) as Map<String, dynamic>);
          // Keep the form visible; no real server or persistent data is used.
          return _json({
            'detail': 'Envío sintético detenido para inspección.',
          }, 400);
        }),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'Cambiar grupo pide motivo antes de enviar y conserva categoría y teléfono',
    (tester) async {
      final writes = <Map<String, dynamic>>[];
      await _open(tester, writes);
      await _tap(tester, find.byType(DropdownButtonFormField<int>));
      await _tap(tester, find.text('Grupo Tarde').last);
      final save = find.widgetWithText(FilledButton, 'Guardar cambios');
      await _tap(tester, save);
      expect(writes, isEmpty);
      expect(
        find.text('Explica el motivo del cambio de grupo.'),
        findsOneWidget,
      );
      final reason = find.byKey(const ValueKey('student-group-change-reason'));
      await tester.ensureVisible(reason);
      await tester.enterText(
        reason,
        'Adecuación del entrenamiento acordada con la docente',
      );
      await _tap(tester, save);
      expect(writes, hasLength(1));
      expect(writes.single['group_id'], 2);
      expect(
        writes.single['group_change_reason'],
        contains('acordada con la docente'),
      );
      expect(writes.single, isNot(contains('contact_phone')));
      expect(writes.single.containsKey('category'), isFalse);
    },
  );

  testWidgets('Mantener grupo no pide motivo ni envía un traslado', (
    tester,
  ) async {
    final writes = <Map<String, dynamic>>[];
    await _open(tester, writes);
    expect(
      find.byKey(const ValueKey('student-group-change-reason')),
      findsNothing,
    );
    await tester.enterText(
      find.byType(TextFormField).first,
      'Emilia Rojas Solís Leiva',
    );
    await _tap(tester, find.widgetWithText(FilledButton, 'Guardar cambios'));
    expect(writes, hasLength(1));
    expect(writes.single['group_id'], 1);
    expect(writes.single.containsKey('group_change_reason'), isFalse);
  });
}
