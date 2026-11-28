import 'dart:async';

import 'package:club_ayuwn/bank_transfer_dialog.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

const chargeId = '00000000-0000-4000-8000-000000000001';
const transferId = '00000000-0000-4000-8000-000000000002';
final charge = <String, dynamic>{
  'id': chargeId,
  'kind': 'monthly',
  'amount': 30000,
  'student_name': 'Emilia Rojas Solís',
};
Map<String, dynamic> receipt({String id = transferId}) => {
  'transfer': {
    'id': id,
    'charge_id': chargeId,
    'kind': 'monthly',
    'amount': 30000,
    'currency': 'CLP',
    'method': 'bank_transfer',
    'is_test': true,
    'reference': 'DEMO-12345',
    'received_on': '2026-11-24',
    'verified_at_display': '24/11/2026 16:00:00',
    'verified_by_name': 'Administración',
  },
};

Future<void> tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> open(
  WidgetTester tester,
  TransferCall call, {
  String identifier = transferId,
}) async {
  tester.view.physicalSize = const Size(1100, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: InkRipple.splashFactory),
      home: Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            onPressed: () => showDialog<bool>(
              context: context,
              builder: (_) => BankTransferDialog(
                charge: charge,
                receiptId: identifier,
                call: call,
              ),
            ),
            child: const Text('Abrir'),
          ),
        ),
      ),
    ),
  );
  await tap(tester, find.text('Abrir'));
}

void main() {
  testWidgets(
    'El recibo histórico solo consulta y no ofrece registrar ni editar',
    (tester) async {
      final calls = <String>[];
      await open(tester, (method, path, [body]) async {
        calls.add(method);
        expect(path, '/api/pagos/transferencias/$transferId/');
        expect(body, isNull);
        return receipt();
      });
      expect(calls, ['GET']);
      expect(find.text('Referencia: DEMO-12345'), findsOneWidget);
      expect(find.text('Recepción: 24/11/2026'), findsOneWidget);
      expect(find.byType(TextFormField), findsNothing);
      expect(find.byType(CheckboxListTile), findsNothing);
      expect(find.textContaining('Confirmar transferencia'), findsNothing);
      await tap(tester, find.text('Actualizar'));
      expect(calls, ['GET', 'GET']);
    },
  );
  testWidgets('Una denegación nueva elimina los datos anteriores', (
    tester,
  ) async {
    var denied = false;
    await open(tester, (method, path, [body]) async {
      if (denied) throw const TransferFailure(403);
      return receipt();
    });
    denied = true;
    await tap(tester, find.text('Actualizar'));
    expect(find.textContaining('DEMO-12345'), findsNothing);
    expect(find.text('Emilia Rojas Solís'), findsNothing);
    expect(find.textContaining('Ya no tienes autorización'), findsOneWidget);
    expect(find.text('Actualizar'), findsNothing);
  });
  testWidgets('Un recibo de otra transferencia no se muestra', (tester) async {
    await open(tester, (method, path, [body]) async => receipt(id: chargeId));
    expect(find.textContaining('DEMO-12345'), findsNothing);
    expect(find.textContaining('No pudimos consultar'), findsOneWidget);
  });
  testWidgets('Un fallo de red permite reconsultar sin escrituras', (
    tester,
  ) async {
    var attempts = 0;
    await open(tester, (method, path, [body]) async {
      expect(method, 'GET');
      if (attempts++ == 0) throw const TransferFailure(503);
      return receipt();
    });
    await tap(tester, find.text('Actualizar'));
    expect(find.text('Referencia: DEMO-12345'), findsOneWidget);
    expect(attempts, 2);
  });
  testWidgets('Una consulta tardía tras cerrar no restaura el recibo', (
    tester,
  ) async {
    final pending = Completer<Map<String, dynamic>>();
    var first = true;
    await open(tester, (method, path, [body]) async {
      if (first) {
        first = false;
        return receipt();
      }
      return pending.future;
    });
    await tester.tap(find.text('Actualizar'));
    await tester.pump();
    await tester.tap(find.text('Cerrar'));
    await tester.pump();
    pending.complete(receipt());
    await tester.pumpAndSettle();
    expect(find.byType(BankTransferDialog), findsNothing);
    expect(tester.takeException(), isNull);
  });
  testWidgets('Sin identificador válido no solicita alta ni consulta', (
    tester,
  ) async {
    var calls = 0;
    await open(tester, (method, path, [body]) async {
      calls++;
      return receipt();
    }, identifier: '');
    expect(calls, 0);
    expect(find.textContaining('No pudimos consultar'), findsOneWidget);
  });
}
