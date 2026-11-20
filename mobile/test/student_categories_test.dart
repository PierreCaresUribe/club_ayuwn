import 'dart:convert';

import 'package:club_ayuwn/student_edit_page.dart';
import 'package:club_ayuwn/student_registration_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _categories = [
  {'code': 'INICIO', 'name': 'Inicio'},
  {'code': 'INTERMEDIO', 'name': 'Intermedio'},
  {'code': 'PREPARACION', 'name': 'Preparación'},
  {'code': 'FEDERADA', 'name': 'Federada'},
];
const _groups = [
  {'id': 1, 'name': 'Grupo Mañana'},
];

http.Response _json(Object data, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(data)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Object _ficha({
  String? category,
  Map<String, Object?>? enrollment,
  Map<String, Object?>? lastEnrollment,
  bool isWithdrawn = false,
  bool canWithdraw = false,
}) => {
  'id': 1,
  'display_name': 'Emilia Rojas Solís',
  'revision': 0,
  'group_id': 1,
  'groups': _groups,
  'category': category,
  'category_name': category == null ? null : 'Intermedio',
  'categories': _categories,
  'can_assign_initial_category': category == null,
  'current_enrollment': enrollment,
  'last_enrollment': lastEnrollment,
  'is_withdrawn': isWithdrawn,
  'can_withdraw_enrollment': canWithdraw,
  'today': '2026-11-20',
  'profile': {
    'birth_date': '2014-06-10',
    'contact_phone': '+56900000000',
    'address': '',
    'run': null,
  },
};

Future<void> _pump(WidgetTester tester, Widget page) async {
  tester.view.physicalSize = const Size(1000, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: page,
    ),
  );
  await tester.pumpAndSettle();
}

http.Client _client(Future<http.Response> Function(http.Request) action) =>
    MockClient((request) async {
      expect(request.followRedirects, isFalse);
      expect(
        request.headers['Authorization'],
        'Bearer synthetic-category-token',
      );
      return action(request);
    });

void main() {
  const enrollmentId = '00000000-0000-4000-8000-000000000001';
  const activeEnrollment = {
    'id': enrollmentId,
    'status': 'habilitada',
    'status_name': 'Habilitada',
    'starts_at_display': '20/11/2026 17:00:00',
  };
  Object withdrawalFicha(bool retired) => _ficha(
    category: 'INTERMEDIO',
    enrollment: retired ? null : activeEnrollment,
    canWithdraw: !retired,
    isWithdrawn: retired,
    lastEnrollment: retired
        ? {
            ...activeEnrollment,
            'status': 'finalizada',
            'status_name': 'Finalizada',
            'ends_at_display': '20/11/2026 18:00:00',
          }
        : null,
  );
  Object withdrawalResponse() => {
    'id': 1,
    'enrollment_id': enrollmentId,
    'status': 'finalizada',
    'revision': 1,
  };

  Future<void> openWithdrawal(
    WidgetTester tester,
    Future<http.Response> Function(http.Request) handler,
  ) async {
    await _pump(
      tester,
      StudentEditPage(
        accessToken: 'synthetic-category-token',
        studentId: 1,
        clientFactory: () => _client(handler),
      ),
    );
    await tester.tap(find.byKey(const ValueKey('withdraw-student')));
    await tester.pumpAndSettle();
  }

  Future<void> confirmWithdrawal(WidgetTester tester) async {
    await tester.enterText(
      find.byKey(const ValueKey('student-withdrawal-reason')),
      'Retiro voluntario',
    );
    await tester.tap(find.byKey(const ValueKey('confirm-student-withdrawal')));
    await tester.pumpAndSettle();
  }

  testWidgets('Retiro pide motivo antes de enviar la solicitud', (
    tester,
  ) async {
    var writes = 0;
    await openWithdrawal(tester, (request) async {
      if (request.method == 'POST') writes++;
      return _json(withdrawalFicha(false));
    });
    await tester.tap(find.byKey(const ValueKey('confirm-student-withdrawal')));
    await tester.pumpAndSettle();
    expect(find.text('Escribe el motivo del retiro.'), findsOneWidget);
    expect(writes, 0);
  });

  testWidgets(
    'Retiro confirmado muestra matrícula finalizada y ficha sin edición',
    (tester) async {
      var retired = false;
      await openWithdrawal(tester, (request) async {
        if (request.method == 'GET') return _json(withdrawalFicha(retired));
        expect(request.url.path, '/api/alumnas/1/retirar/');
        final data = jsonDecode(request.body) as Map;
        expect(data['enrollment_id'], enrollmentId);
        expect(data['reason'], 'Retiro voluntario');
        expect(data['revision'], 0);
        expect(data['request_id'], isA<String>());
        retired = true;
        return _json(withdrawalResponse());
      });
      await confirmWithdrawal(tester);
      expect(find.text('Retiro registrado.'), findsOneWidget);
      expect(find.text('Matrícula: Finalizada'), findsOneWidget);
      expect(find.text('Hasta: 20/11/2026 18:00:00'), findsOneWidget);
      expect(find.byKey(const ValueKey('withdraw-student')), findsNothing);
      expect(
        tester
            .widget<FilledButton>(
              find.widgetWithText(FilledButton, 'Guardar cambios'),
            )
            .onPressed,
        isNull,
      );
    },
  );

  testWidgets('Cancelar retiro no envía una solicitud', (tester) async {
    var writes = 0;
    await openWithdrawal(tester, (request) async {
      if (request.method == 'POST') writes++;
      return _json(withdrawalFicha(false));
    });
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(writes, 0);
    expect(find.text('Matrícula: Habilitada'), findsOneWidget);
  });

  testWidgets(
    'Reintento de retiro sin confirmación conserva identificador y datos',
    (tester) async {
      final payloads = <String>[];
      var retired = false;
      await openWithdrawal(tester, (request) async {
        if (request.method == 'GET') return _json(withdrawalFicha(retired));
        payloads.add(request.body);
        if (payloads.length == 1)
          throw http.ClientException('Conexión interrumpida');
        retired = true;
        return _json(withdrawalResponse());
      });
      await confirmWithdrawal(tester);
      expect(find.text('Retiro registrado.'), findsNothing);
      expect(find.text('Reintentar retiro pendiente'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('withdraw-student')));
      await tester.pumpAndSettle();
      expect(payloads.length, 2);
      expect(payloads[1], payloads[0]);
      expect(find.text('Matrícula: Finalizada'), findsOneWidget);
    },
  );

  testWidgets('Retiro rechazado por el servidor no muestra éxito', (
    tester,
  ) async {
    await openWithdrawal(
      tester,
      (request) async => request.method == 'GET'
          ? _json(withdrawalFicha(false))
          : _json({'detail': 'Permiso revocado.'}, 403),
    );
    await confirmWithdrawal(tester);
    expect(find.text('Retiro registrado.'), findsNothing);
    expect(find.text('Matrícula: Finalizada'), findsNothing);
    expect(
      find.text('Tu cuenta no tiene permiso para editar esta ficha.'),
      findsOneWidget,
    );
  });

  testWidgets(
    'Muestra matrícula y fecha del servidor sin controles para cambiar su estado',
    (tester) async {
      await _pump(
        tester,
        StudentEditPage(
          accessToken: 'synthetic-category-token',
          studentId: 1,
          clientFactory: () => _client(
            (request) async => _json(
              _ficha(
                category: 'INTERMEDIO',
                enrollment: {
                  'id': '00000000-0000-4000-8000-000000000001',
                  'status': 'habilitada',
                  'status_name': 'Habilitada',
                  'starts_at_display': '20/11/2026 17:00:00',
                },
              ),
            ),
          ),
        ),
      );
      expect(find.text('Matrícula: Habilitada'), findsOneWidget);
      expect(find.text('Desde: 20/11/2026 17:00:00'), findsOneWidget);
      expect(find.text('Categoría: Intermedio'), findsOneWidget);
      expect(find.text('Suspender'), findsNothing);
      expect(find.text('Finalizar matrícula'), findsNothing);
    },
  );

  testWidgets('No presenta una matrícula inválida como habilitada', (
    tester,
  ) async {
    await _pump(
      tester,
      StudentEditPage(
        accessToken: 'synthetic-category-token',
        studentId: 1,
        clientFactory: () => _client(
          (request) async => _json(_ficha(enrollment: {'status_name': 7})),
        ),
      ),
    );
    expect(find.text('La respuesta del servidor es inválida.'), findsOneWidget);
    expect(find.text('Matrícula: Habilitada'), findsNothing);
  });

  testWidgets(
    'Registra categoría inicial con código confirmado sin enviar cambios de grupo',
    (tester) async {
      var writes = 0;
      await _pump(
        tester,
        StudentEditPage(
          accessToken: 'synthetic-category-token',
          studentId: 1,
          clientFactory: () => _client((request) async {
            if (request.method == 'GET') return _json(_ficha());
            writes++;
            expect(request.method, 'POST');
            expect(request.url.path, '/api/alumnas/1/categoria-inicial/');
            expect(jsonDecode(request.body), {
              'category': 'PREPARACION',
              'revision': 0,
            });
            return _json({
              'id': 1,
              'revision': 1,
              'category': 'PREPARACION',
              'category_name': 'Preparación',
            });
          }),
        ),
      );
      expect(find.text('Categoría: Sin categoría registrada'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('assign-initial-category')));
      await tester.pumpAndSettle();
      for (final category in _categories) {
        expect(find.text(category['name']!), findsOneWidget);
      }
      await tester.tap(
        find.byKey(const ValueKey('initial-category-PREPARACION')),
      );
      await tester.pumpAndSettle();
      expect(writes, 1);
      expect(find.text('Categoría: Preparación'), findsOneWidget);
      expect(find.text('Categoría inicial registrada.'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('assign-initial-category')),
        findsNothing,
      );
      expect(find.text('Grupo Mañana'), findsOneWidget);
    },
  );

  testWidgets('Cancelar selección inicial no modifica la ficha', (
    tester,
  ) async {
    var writes = 0;
    await _pump(
      tester,
      StudentEditPage(
        accessToken: 'synthetic-category-token',
        studentId: 1,
        clientFactory: () => _client((request) async {
          if (request.method != 'GET') writes++;
          return _json(_ficha());
        }),
      ),
    );
    await tester.tap(find.byKey(const ValueKey('assign-initial-category')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancelar'));
    await tester.pumpAndSettle();
    expect(writes, 0);
    expect(find.text('Categoría: Sin categoría registrada'), findsOneWidget);
  });

  testWidgets('Conflicto de categoría exige recargar y no muestra éxito', (
    tester,
  ) async {
    await _pump(
      tester,
      StudentEditPage(
        accessToken: 'synthetic-category-token',
        studentId: 1,
        clientFactory: () => _client(
          (request) async => request.method == 'GET'
              ? _json(_ficha())
              : _json({
                  'detail': 'La alumna ya tiene categoría. Recarga la ficha.',
                }, 409),
        ),
      ),
    );
    await tester.tap(find.byKey(const ValueKey('assign-initial-category')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('initial-category-INICIO')));
    await tester.pumpAndSettle();
    expect(
      find.text('La alumna ya tiene categoría. Recarga la ficha.'),
      findsOneWidget,
    );
    expect(find.text('Recargar ficha'), findsOneWidget);
    expect(find.text('Categoría inicial registrada.'), findsNothing);
    expect(
      tester
          .widget<OutlinedButton>(
            find.byKey(const ValueKey('assign-initial-category')),
          )
          .onPressed,
      isNull,
    );
  });

  testWidgets(
    'Ficha con categoría no ofrece sobrescribirla desde edición administrativa',
    (tester) async {
      await _pump(
        tester,
        StudentEditPage(
          accessToken: 'synthetic-category-token',
          studentId: 1,
          clientFactory: () =>
              _client((request) async => _json(_ficha(category: 'INTERMEDIO'))),
        ),
      );
      expect(find.text('Categoría: Intermedio'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('assign-initial-category')),
        findsNothing,
      );
    },
  );

  Future<void> registrationForm(
    WidgetTester tester,
    void Function(http.Request) onPost,
  ) async {
    await _pump(
      tester,
      StudentRegistrationPage(
        accessToken: 'synthetic-category-token',
        initialGroupId: 1,
        clientFactory: () => _client((request) async {
          if (request.method == 'GET')
            return _json({
              'groups': _groups,
              'categories': _categories,
              'today': '2026-11-20',
              'guardians': [
                {'id': 7, 'name': 'Camila Solís Leiva'},
              ],
            });
          onPost(request);
          return _json({
            'display_name': ['Registro sintético detenido para inspección.'],
          }, 400);
        }),
      ),
    );
    await tester.enterText(
      find.byType(TextFormField).first,
      'Julieta Fuentes Contreras',
    );
    final guardian = find.byKey(const ValueKey('registration-guardian'));
    for (final entry in {
      'student-birth-date': '2014-06-10',
      'student-contact-phone': '+56900000000',
    }.entries) {
      final field = find.byKey(ValueKey(entry.key));
      await tester.ensureVisible(field);
      await tester.enterText(field, entry.value);
    }
    await tester.ensureVisible(guardian);
    await tester.tap(
      find.descendant(of: guardian, matching: find.byType(TextField)),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Camila Solís Leiva').last);
    await tester.pumpAndSettle();
  }

  testWidgets('Alta envía categoría separada de grupo y apoderado', (
    tester,
  ) async {
    var writes = 0;
    await registrationForm(tester, (request) {
      writes++;
      final data = jsonDecode(request.body) as Map;
      expect(data['category'], 'PREPARACION');
      expect(data['group_id'], 1);
      expect(data['guardian_id'], 7);
      expect(data['display_name'], 'Julieta Fuentes Contreras');
      expect(data['request_id'], isA<String>());
      expect(data['birth_date'], '2014-06-10');
      expect(data['contact_phone'], '+56900000000');
      expect(data['address'], '');
      expect(data['run'], '');
    });
    await tester.ensureVisible(
      find.byKey(const ValueKey('registration-category')),
    );
    await tester.tap(find.byKey(const ValueKey('registration-category')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Preparación').last);
    await tester.pumpAndSettle();
    await tester.ensureVisible(
      find.widgetWithText(FilledButton, 'Registrar alumna'),
    );
    await tester.tap(find.widgetWithText(FilledButton, 'Registrar alumna'));
    await tester.pumpAndSettle();
    expect(writes, 1);
  });

  testWidgets('Alta sin categoría pide elegirla sin enviar la solicitud', (
    tester,
  ) async {
    var writes = 0;
    await registrationForm(tester, (_) => writes++);
    await tester.ensureVisible(
      find.widgetWithText(FilledButton, 'Registrar alumna'),
    );
    await tester.tap(find.widgetWithText(FilledButton, 'Registrar alumna'));
    await tester.pumpAndSettle();
    expect(writes, 0);
    expect(find.text('Selecciona una categoría.'), findsOneWidget);
  });
}
