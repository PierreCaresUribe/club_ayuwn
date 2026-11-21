import 'dart:convert';

import 'package:club_ayuwn/category_progress_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
const _choices = [
  {'code': 'INICIO', 'name': 'Inicio'},
  {'code': 'INTERMEDIO', 'name': 'Intermedio'},
  {'code': 'PREPARACION', 'name': 'Preparación'},
  {'code': 'FEDERADA', 'name': 'Federada'},
];
Map<String, dynamic> _body({
  bool teacher = true,
  bool changed = false,
  bool initial = true,
  bool next = false,
}) => {
  'student': {
    'id': 1,
    'display_name': 'Emilia Rojas Solís',
    'revision': changed ? 4 : 3,
    'group_id': 1,
    'category': initial ? (changed ? 'PREPARACION' : 'INTERMEDIO') : null,
    'category_name': initial ? (changed ? 'Preparación' : 'Intermedio') : null,
  },
  'can_change': teacher && initial,
  'categories': _choices,
  'count': changed
      ? 2
      : initial
      ? 1
      : 0,
  'next': next ? 'https://example.invalid/not-our-api/' : null,
  'results': [
    if (changed)
      {
        'id': 2,
        'before': {'code': 'INTERMEDIO', 'name': 'Intermedio'},
        'after': {'code': 'PREPARACION', 'name': 'Preparación'},
        'source': 'teacher',
        'source_name': 'Decisión docente',
        'actor_name': 'Natalia Ferrada Rivas',
        'reason': teacher ? 'Dominio técnico observado' : null,
        'created_at_display': '21/11/2026 16:00:00',
      },
    if (initial)
      {
        'id': 1,
        'before': null,
        'after': {'code': 'INTERMEDIO', 'name': 'Intermedio'},
        'source': 'initial',
        'source_name': 'Categoría inicial',
        'actor_name': 'Administración',
        'reason': null,
        'created_at_display': '20/11/2026 18:00:00',
      },
  ],
};
Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<List<bool?>> _open(
  WidgetTester tester,
  Future<http.Response> Function(http.Request) handler,
) async {
  tester.view.physicalSize = const Size(1000, 1800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final results = <bool?>[];
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            child: const Text('Abrir categoría'),
            onPressed: () async {
              results.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => CategoryProgressPage(
                      accessToken: 'synthetic-category-token',
                      studentId: 1,
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(request.url.host, 'club-ayuwn.onrender.com');
                        expect(request.url.path, '/api/alumnas/1/categoria/');
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-category-token',
                        );
                        return handler(request);
                      }),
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
  await _tap(tester, find.text('Abrir categoría'));
  return results;
}

Future<void> _fill(WidgetTester tester) async {
  await _tap(tester, find.byKey(const ValueKey('category-change')));
  await _tap(tester, find.byKey(const ValueKey('category-decision-choice')));
  await _tap(tester, find.text('Preparación').last);
  await tester.enterText(
    find.byKey(const ValueKey('category-decision-reason')),
    'Dominio técnico observado',
  );
}

void main() {
  testWidgets(
    'Apoderada consulta categoría e historia sin cambiar ni ver motivos internos',
    (tester) async {
      await _open(tester, (request) async {
        expect(request.method, 'GET');
        return _json(_body(teacher: false, changed: true));
      });
      expect(find.text('Categoría actual: Preparación'), findsOneWidget);
      expect(find.text('Intermedio → Preparación'), findsOneWidget);
      expect(find.text('Categoría inicial · Administración'), findsOneWidget);
      expect(find.text('Cambiar categoría'), findsNothing);
      expect(find.textContaining('Motivo:'), findsNothing);
    },
  );
  testWidgets(
    'Exige elección y motivo y luego envía solo cambio de categoría',
    (tester) async {
      Map<String, dynamic>? command;
      await _open(tester, (request) async {
        if (request.method == 'POST') {
          command = jsonDecode(request.body);
          return _json(_body(changed: true));
        }
        return _json(_body(changed: command != null));
      });
      await _tap(tester, find.byKey(const ValueKey('category-change')));
      await _tap(tester, find.byKey(const ValueKey('category-decision-save')));
      expect(command, isNull);
      expect(find.text('Selecciona una categoría diferente.'), findsOneWidget);
      expect(find.text('Indica el fundamento deportivo.'), findsOneWidget);
      await _tap(tester, find.text('Volver'));
      expect(command, isNull);
      await _fill(tester);
      await _tap(tester, find.byKey(const ValueKey('category-decision-save')));
      expect(command!.keys.toSet(), {
        'request_id',
        'revision',
        'category',
        'reason',
      });
      expect(command!['category'], 'PREPARACION');
      expect(command!['revision'], 3);
      expect(
        find.text('Categoría actualizada; grupo conservado.'),
        findsOneWidget,
      );
      expect(find.text('Intermedio → Preparación'), findsOneWidget);
    },
  );
  testWidgets('Conflicto exige recargar y no declara exitoso el cambio', (
    tester,
  ) async {
    await _open(
      tester,
      (request) async => request.method == 'POST'
          ? _json({'detail': 'Conflicto'}, 409)
          : _json(_body()),
    );
    await _fill(tester);
    await _tap(tester, find.byKey(const ValueKey('category-decision-save')));
    expect(find.text('Actualizar ficha'), findsOneWidget);
    expect(find.text('Categoría actualizada; grupo conservado.'), findsNothing);
    await _tap(tester, find.text('Actualizar ficha'));
    expect(find.text('Categoría actual: Intermedio'), findsOneWidget);
  });
  testWidgets('Un resultado incierto conserva el envío al volver y reabrir', (
    tester,
  ) async {
    final writes = <String>[];
    await _open(tester, (request) async {
      if (request.method == 'POST') {
        writes.add(request.body);
        return writes.length == 1
            ? _json({'detail': 'Indisponible'}, 503)
            : _json(_body(changed: true));
      }
      return _json(_body(changed: writes.isNotEmpty));
    });
    await _fill(tester);
    await _tap(tester, find.byKey(const ValueKey('category-decision-save')));
    expect(find.text('Reintentar envío'), findsOneWidget);
    await _tap(tester, find.text('Volver'));
    await _tap(tester, find.text('Reintentar cambio pendiente'));
    expect(
      tester
          .widget<TextFormField>(
            find.byKey(const ValueKey('category-decision-reason')),
          )
          .enabled,
      isFalse,
    );
    await _tap(tester, find.byKey(const ValueKey('category-decision-save')));
    expect(writes.length, 2);
    expect(writes[1], writes[0]);
    expect(
      find.text('Categoría actualizada; grupo conservado.'),
      findsOneWidget,
    );
  });
  testWidgets(
    'Una denegación borra datos anteriores y una sesión vencida sale',
    (tester) async {
      var gets = 0;
      final results = await _open(tester, (request) async {
        gets++;
        return gets == 1
            ? _json(_body())
            : _json({'detail': 'Denegado'}, gets == 2 ? 403 : 401);
      });
      await _tap(tester, find.text('Actualizar'));
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      expect(find.text('Categoría actual: Intermedio'), findsNothing);
      expect(find.text('Cambiar categoría'), findsNothing);
      expect(find.text('Sin cambios de categoría registrados.'), findsNothing);
      await _tap(tester, find.text('Actualizar'));
      expect(results, [true]);
    },
  );
  testWidgets('Sin categoría inicial informa y no ofrece asignación docente', (
    tester,
  ) async {
    await _open(tester, (request) async {
      expect(request.method, 'GET');
      return _json(_body(initial: false));
    });
    expect(
      find.text(
        'Administración debe registrar primero la categoría inicial confirmada.',
      ),
      findsOneWidget,
    );
    expect(find.text('Cambiar categoría'), findsNothing);
    expect(find.text('Sin cambios de categoría registrados.'), findsOneWidget);
  });
  testWidgets(
    'Paginación usa API configurada y no sigue la dirección recibida',
    (tester) async {
      final pages = <String?>[];
      await _open(tester, (request) async {
        final page = request.url.queryParameters['page'];
        pages.add(page);
        return _json(_body(next: page == '1'));
      });
      await _tap(tester, find.byTooltip('Página siguiente'));
      expect(pages, ['1', '2']);
      expect(find.text('Página 2'), findsOneWidget);
    },
  );
}
