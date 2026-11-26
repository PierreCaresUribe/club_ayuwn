import 'package:club_ayuwn/charge_correction.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

const id = '00000000-0000-4000-8000-000000000001';
const replacement = '00000000-0000-4000-8000-000000000002';
const charge = <String, dynamic>{
  'id': id,
  'kind': 'monthly',
  'student_name': 'Emilia Rojas Solís',
  'amount': 30000,
  'can_correct': true,
};
Map<String, dynamic> receipt(Map<String, Object?> body) => {
  'correction': {
    'original_id': id,
    'replacement_id': replacement,
    'kind': 'monthly',
    'amount': body['amount'],
    'previous_amount': body['expected_amount'],
    'reason': body['reason'],
    'due_date': '2026-12-01',
    'at': '26/11/2026 09:00:00',
    'actor_name': 'Administración',
  },
};

Future<void> open(
  WidgetTester tester,
  CorrectionCall call, {
  Future<void> Function()? changed,
}) async {
  tester.view.physicalSize = const Size(1000, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: Scaffold(
        body: ChargeCorrectionControl(
          charge: charge,
          call: call,
          onChanged: changed ?? () async {},
        ),
      ),
    ),
  );
  await tester.tap(find.text('Corregir monto'));
  await tester.pumpAndSettle();
}

Future<void> enter(WidgetTester tester) async {
  await tester.enterText(find.byType(TextFormField).at(0), '20000');
  await tester.enterText(
    find.byType(TextFormField).at(1),
    'Monto autorizado corregido.',
  );
}

Future<void> confirm(WidgetTester tester) async {
  await tester.ensureVisible(find.text('Confirmar corrección'));
  await tester.tap(find.text('Confirmar corrección'));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('Exige nuevo monto y motivo sin corregir al volver', (
    tester,
  ) async {
    var calls = 0;
    await open(tester, (method, path, [body]) async {
      calls++;
      return receipt(body!);
    });
    await confirm(tester);
    expect(find.text('Debe ser distinto del original.'), findsOneWidget);
    expect(find.text('Indica el motivo.'), findsOneWidget);
    expect(calls, 0);
    await tester.tap(find.text('Volver'));
    await tester.pumpAndSettle();
    expect(calls, 0);
  });
  testWidgets('Solo recarga cuando el servidor confirma el reemplazo exacto', (
    tester,
  ) async {
    var refreshed = 0;
    await open(
      tester,
      (method, path, [body]) async {
        expect(method, 'POST');
        expect(path, '/api/cobros/monthly/$id/corregir/');
        expect(body!['expected_amount'], 30000);
        expect(body['amount'], 20000);
        expect(body.keys.toSet(), {
          'request_id',
          'expected_amount',
          'amount',
          'reason',
        });
        return receipt(body);
      },
      changed: () async {
        refreshed++;
      },
    );
    await enter(tester);
    await confirm(tester);
    expect(refreshed, 1);
    expect(find.text('Confirmar corrección'), findsNothing);
  });
  testWidgets('Pérdida de respuesta reintenta el mismo identificador y datos', (
    tester,
  ) async {
    final requests = <Map<String, Object?>>[];
    await open(tester, (method, path, [body]) async {
      requests.add(Map.from(body!));
      if (requests.length == 1) throw Exception('Synthetic network loss');
      return receipt(body);
    });
    await enter(tester);
    await confirm(tester);
    expect(find.textContaining('Reintenta la misma solicitud'), findsOneWidget);
    await tester.tap(find.text('Reintentar la misma corrección'));
    await tester.pumpAndSettle();
    expect(requests, hasLength(2));
    expect(requests[0], requests[1]);
  });
  testWidgets('Conflicto de pago pendiente no muestra una corrección exitosa', (
    tester,
  ) async {
    var refreshed = 0;
    await open(
      tester,
      (method, path, [body]) async {
        throw const CorrectionFailure(409);
      },
      changed: () async {
        refreshed++;
      },
    );
    await enter(tester);
    await confirm(tester);
    expect(find.textContaining('No se corrigió'), findsOneWidget);
    expect(refreshed, 0);
    expect(
      tester
          .widget<FilledButton>(
            find.widgetWithText(FilledButton, 'Confirmar corrección'),
          )
          .onPressed,
      isNull,
    );
  });
  testWidgets('Un recibo de otro cobro no se acepta ni limpia el envío', (
    tester,
  ) async {
    var refreshed = 0;
    await open(
      tester,
      (method, path, [body]) async {
        final result = receipt(body!);
        (result['correction'] as Map)['original_id'] = replacement;
        return result;
      },
      changed: () async {
        refreshed++;
      },
    );
    await enter(tester);
    await confirm(tester);
    expect(refreshed, 0);
    expect(find.text('Reintentar la misma corrección'), findsOneWidget);
  });
}
