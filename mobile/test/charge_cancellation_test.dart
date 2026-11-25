import 'dart:async';

import 'package:club_ayuwn/charge_cancellation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

const id = '00000000-0000-4000-8000-000000000001';
final charge = <String, dynamic>{
  'id': id,
  'kind': 'monthly',
  'student_name': 'Emilia Rojas Solís',
  'can_cancel': true,
};
Map<String, dynamic> receipt(Map<String, Object?> body) => {
  'cancellation': {
    'id': '00000000-0000-4000-8000-000000000002',
    'charge_id': id,
    'kind': 'monthly',
    'status': 'cancelled',
    'reason': body['reason'],
    'at': '24/11/2026 20:00:00',
    'actor_name': 'Administración',
  },
};
Future<void> open(
  WidgetTester tester,
  CancellationCall call, {
  Future<void> Function()? changed,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: Scaffold(
        body: ChargeCancellationControl(
          charge: charge,
          call: call,
          onChanged: changed ?? () async {},
        ),
      ),
    ),
  );
  await tester.tap(find.text('Anular cobro'));
  await tester.pumpAndSettle();
}

Future<void> confirm(WidgetTester tester) async {
  await tester.enterText(
    find.byType(TextFormField),
    'Cobro duplicado por error.',
  );
  await tester.ensureVisible(find.text('Confirmar anulación'));
  await tester.tap(find.text('Confirmar anulación'));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('Exige motivo y permite volver sin enviar solicitudes', (
    tester,
  ) async {
    var calls = 0;
    await open(tester, (method, path, [body]) async {
      calls++;
      return receipt(body!);
    });
    await tester.tap(find.text('Confirmar anulación'));
    await tester.pumpAndSettle();
    expect(find.text('Indica el motivo.'), findsOneWidget);
    expect(calls, 0);
    expect(find.textContaining('no devuelve dinero'), findsOneWidget);
    await tester.tap(find.text('Volver'));
    await tester.pumpAndSettle();
    expect(calls, 0);
  });
  testWidgets('Solo confirma tras recibir el recibo del servidor y recarga', (
    tester,
  ) async {
    var refreshed = false;
    String? usedPath;
    await open(
      tester,
      (method, path, [body]) async {
        expect(method, 'POST');
        usedPath = path;
        return receipt(body!);
      },
      changed: () async {
        refreshed = true;
      },
    );
    await confirm(tester);
    expect(usedPath, '/api/cobros/monthly/$id/anular/');
    expect(refreshed, isTrue);
    expect(find.text('Confirmar anulación'), findsNothing);
  });
  testWidgets(
    'La pérdida de red reintenta con el mismo identificador y motivo',
    (tester) async {
      final requests = <Map<String, Object?>>[];
      await open(tester, (method, path, [body]) async {
        requests.add(Map.from(body!));
        if (requests.length == 1) throw TimeoutException('test');
        return receipt(body);
      });
      await confirm(tester);
      expect(find.textContaining('No pudimos confirmar'), findsOneWidget);
      await tester.tap(find.text('Reintentar comprobación'));
      await tester.pumpAndSettle();
      expect(requests.length, 2);
      expect(requests[0], requests[1]);
    },
  );
  testWidgets('Un conflicto no muestra éxito y exige revisar el cobro', (
    tester,
  ) async {
    var refreshed = false;
    await open(
      tester,
      (method, path, [body]) async {
        throw const CancellationFailure(409);
      },
      changed: () async {
        refreshed = true;
      },
    );
    await confirm(tester);
    expect(find.textContaining('No se anuló el cobro'), findsOneWidget);
    expect(refreshed, isFalse);
    expect(
      tester
          .widget<FilledButton>(
            find.widgetWithText(FilledButton, 'Confirmar anulación'),
          )
          .onPressed,
      isNull,
    );
  });
  testWidgets('Una respuesta de otro cobro no confirma esta anulación', (
    tester,
  ) async {
    var refreshed = false;
    await open(
      tester,
      (method, path, [body]) async {
        final data = receipt(body!);
        (data['cancellation'] as Map)['charge_id'] = 'otro';
        return data;
      },
      changed: () async {
        refreshed = true;
      },
    );
    await confirm(tester);
    expect(refreshed, isFalse);
    expect(find.textContaining('No pudimos confirmar'), findsOneWidget);
  });
  testWidgets('Una denegación de permisos bloquea el envío', (tester) async {
    await open(tester, (method, path, [body]) async {
      throw const CancellationFailure(403);
    });
    await confirm(tester);
    expect(find.textContaining('No tienes autorización'), findsOneWidget);
  });
  testWidgets(
    'La anulación conservada muestra motivo y Administración sin ofrecer repetirla',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: ChargeCancellationControl(
              charge: {
                ...charge,
                'can_cancel': false,
                'cancellation': {
                  'at': '24/11/2026 20:00:00',
                  'reason': 'Emisión incorrecta.',
                },
              },
              call: (method, path, [body]) async => {},
              onChanged: () async {},
            ),
          ),
        ),
      );
      expect(find.text('Anular cobro'), findsNothing);
      expect(find.textContaining('Administración'), findsOneWidget);
      expect(find.textContaining('Emisión incorrecta.'), findsOneWidget);
    },
  );
}
