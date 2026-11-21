import 'dart:convert';

import 'package:club_ayuwn/training_sessions_page.dart';
import 'package:club_ayuwn/notices_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _id = '00000000-0000-4000-8000-000000000001';
http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
Map<String, dynamic> _session({
  bool cancelled = false,
  bool canCancel = true,
}) => {
  'id': _id,
  'group_id': 1,
  'group_name': 'Grupo Mañana',
  'revision': cancelled ? 1 : 0,
  'starts_at_display': '21/11/2026 17:00:00',
  'ends_at_display': '21/11/2026 18:00:00',
  'created_by_name': 'Administración',
  'status': cancelled ? 'cancelled' : 'scheduled',
  'attendance_confirmed': false,
  'can_cancel': canCancel && !cancelled,
  'cancellation_reason': cancelled ? 'Cambio de disponibilidad' : '',
  'cancelled_by_name': cancelled ? 'Administración' : null,
  'cancelled_at_display': cancelled ? '21/11/2026 16:05:00' : null,
};
Object _list(List<Map<String, dynamic>> rows, {bool canCreate = true}) => {
  'count': rows.length,
  'next': null,
  'results': rows,
  'groups': [
    {'id': 1, 'name': 'Grupo Mañana'},
  ],
  'day': '2026-11-21',
  'server_time_local': '2026-11-21T16:00:00',
  'can_create': canCreate,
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
  final result = <bool?>[];
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(alwaysUse24HourFormat: true),
        child: child!,
      ),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            child: const Text('Abrir entrenamientos'),
            onPressed: () async {
              result.add(
                await Navigator.push<bool>(
                  context,
                  MaterialPageRoute(
                    builder: (_) => TrainingSessionsPage(
                      accessToken: 'synthetic-session-token',
                      clientFactory: () => MockClient((request) async {
                        expect(request.followRedirects, isFalse);
                        expect(
                          request.headers['Authorization'],
                          'Bearer synthetic-session-token',
                        );
                        expect(request.url.host, 'club-ayuwn.onrender.com');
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
  await _tap(tester, find.text('Abrir entrenamientos'));
  return result;
}

Future<void> _time(WidgetTester tester, String key, String hour) async {
  await _tap(tester, find.byKey(ValueKey(key)));
  final fields = find.descendant(
    of: find.byType(TimePickerDialog),
    matching: find.byType(TextFormField),
  );
  await tester.enterText(fields.at(0), hour);
  await tester.enterText(fields.at(1), '00');
  await _tap(tester, find.text('OK'));
}

void main() {
  testWidgets(
    'Apoderada consulta entrenamientos sin controles de creación o cancelación',
    (tester) async {
      await _open(tester, (request) async {
        expect(request.method, 'GET');
        return _json(_list([_session(canCancel: false)], canCreate: false));
      });
      expect(find.text('Grupo Mañana'), findsWidgets);
      expect(find.text('Programado'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('create-training-session')),
        findsNothing,
      );
      expect(find.text('Cancelar entrenamiento'), findsNothing);
      expect(find.text('Registrado por: Administración'), findsOneWidget);
    },
  );

  testWidgets(
    'Crear usa fecha del club y reintenta el mismo envío tras perder conexión',
    (tester) async {
      final writes = <Map<String, dynamic>>[];
      var created = false;
      await _open(tester, (request) async {
        if (request.method == 'GET')
          return _json(_list(created ? [_session()] : []));
        expect(request.url.path, '/api/entrenamientos/');
        writes.add(jsonDecode(request.body) as Map<String, dynamic>);
        created = true;
        if (writes.length == 1)
          throw http.ClientException('synthetic lost reply');
        return _json(_session());
      });
      await _tap(tester, find.byKey(const ValueKey('create-training-session')));
      await _time(tester, 'training-start-time', '17');
      await _time(tester, 'training-end-time', '18');
      await _tap(tester, find.byKey(const ValueKey('training-confirm-action')));
      expect(find.text('Reintentar envío'), findsOneWidget);
      await _tap(tester, find.byKey(const ValueKey('training-confirm-action')));
      expect(writes, hasLength(2));
      expect(writes.last, writes.first);
      expect(writes.first['starts_at'], '2026-11-21T17:00:00');
      expect(writes.first['ends_at'], '2026-11-21T18:00:00');
      expect(writes.first.containsKey('created_at'), isFalse);
      expect(writes.first['group_id'], 1);
      expect(find.text('Programado'), findsOneWidget);
    },
  );

  testWidgets(
    'Cancelar exige motivo y actualiza solo tras confirmación del servidor',
    (tester) async {
      var cancelled = false;
      final writes = <Map<String, dynamic>>[];
      await _open(tester, (request) async {
        if (request.method == 'GET')
          return _json(_list([_session(cancelled: cancelled)]));
        expect(request.url.path, '/api/entrenamientos/$_id/cancelar/');
        writes.add(jsonDecode(request.body) as Map<String, dynamic>);
        cancelled = true;
        return _json(_session(cancelled: true));
      });
      await _tap(tester, find.byKey(const ValueKey('cancel-training-$_id')));
      await _tap(tester, find.byKey(const ValueKey('training-confirm-action')));
      expect(writes, isEmpty);
      expect(find.text('Indica el motivo de cancelación.'), findsOneWidget);
      await tester.enterText(
        find.byKey(const ValueKey('training-cancellation-reason')),
        'Cambio de disponibilidad',
      );
      await _tap(tester, find.byKey(const ValueKey('training-confirm-action')));
      expect(writes, hasLength(1));
      expect(writes.single['reason'], 'Cambio de disponibilidad');
      expect(find.text('Cancelado'), findsOneWidget);
      expect(
        find.text('Se publicó un aviso urgente de cancelación.'),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('cancel-training-$_id')), findsNothing);
    },
  );

  testWidgets('Volver de la confirmación no cancela ni envía solicitudes', (
    tester,
  ) async {
    var writes = 0;
    await _open(tester, (request) async {
      if (request.method != 'GET') writes++;
      return _json(_list([_session()]));
    });
    await _tap(tester, find.byKey(const ValueKey('cancel-training-$_id')));
    await _tap(tester, find.text('Volver'));
    expect(writes, 0);
    expect(find.text('Programado'), findsOneWidget);
  });

  for (final status in [403, 503]) {
    testWidgets(
      'Recarga $status retira datos anteriores sin fingir una lista vacía',
      (tester) async {
        var calls = 0;
        await _open(
          tester,
          (_) async =>
              ++calls == 1 ? _json(_list([_session()])) : _json({}, status),
        );
        await _tap(tester, find.text('Actualizar'));
        expect(find.text('Programado'), findsNothing);
        expect(
          find.text('No hay entrenamientos para esta fecha.'),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey('create-training-session')),
          findsNothing,
        );
      },
    );
  }

  testWidgets('Una sesión vencida vuelve indicando expiración', (tester) async {
    final result = await _open(tester, (_) async => _json({}, 401));
    expect(result, [true]);
  });

  testWidgets('La bandeja identifica la cancelación como aviso urgente', (
    tester,
  ) async {
    final notice = {
      'id': _id,
      'title': 'Entrenamiento cancelado',
      'scope': 'group',
      'group_name': 'Grupo Mañana',
      'author_name': 'Administración',
      'created_at': '2026-11-21T19:00:00Z',
      'created_at_display': '21/11/2026 16:00:00',
      'body': 'Cambio de disponibilidad',
      'can_withdraw': false,
      'is_urgent': true,
    };
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(splashFactory: InkRipple.splashFactory),
        home: NoticesPage(
          accessToken: 'synthetic-session-token',
          clientFactory: () => MockClient((request) async {
            if (request.url.path.endsWith('/opciones/'))
              return _json({
                'can_publish': false,
                'can_publish_general': false,
                'groups': [],
              });
            if (request.url.path == '/api/avisos/')
              return _json({
                'count': 1,
                'next': null,
                'results': [notice],
              });
            return _json(notice);
          }),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.textContaining('Urgente'), findsOneWidget);
    await _tap(tester, find.text('Entrenamiento cancelado'));
    expect(find.text('Urgente'), findsOneWidget);
  });
}
