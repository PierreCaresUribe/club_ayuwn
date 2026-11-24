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
Map<String, dynamic> preview({bool allowed = true}) => {
  'charge': charge,
  'server_date': '2026-11-24',
  'can_register': allowed,
  'message': allowed
      ? ''
      : 'Hay un intento de Flow pendiente; debe conciliarse primero.',
};
Map<String, dynamic> confirmed(Map<String, Object?> body) => {
  'transfer': {
    'id': transferId,
    'charge_id': chargeId,
    'kind': 'monthly',
    'amount': 30000,
    'currency': 'CLP',
    'method': 'bank_transfer',
    'is_test': true,
    'reference': body['reference'],
    'received_on': body['received_on'],
    'verified_at_display': '24/11/2026 16:00:00',
    'verified_by_name': 'Administración',
  },
};

Future<void> tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder.hitTestable());
  await tester.pumpAndSettle();
}

Future<void> open(
  WidgetTester tester,
  TransferCall call, {
  ValueChanged<Map<String, Object?>?>? remember,
  String? receiptId,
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
            child: const Text('Abrir'),
            onPressed: () => showDialog<bool>(
              context: context,
              builder: (_) => BankTransferDialog(
                charge: charge,
                call: call,
                remember: remember ?? (_) {},
                receiptId: receiptId,
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tap(tester, find.text('Abrir'));
}

Future<void> fill(WidgetTester tester) async {
  await tester.enterText(find.byType(TextFormField), 'DEMO-12345');
  await tap(tester, find.byType(CheckboxListTile));
}

void main() {
  testWidgets('Exige verificación bancaria y no registra solo con referencia', (
    tester,
  ) async {
    var posts = 0;
    await open(tester, (method, path, [body]) async {
      if (method == 'POST') posts++;
      return preview();
    });
    await tester.enterText(find.byType(TextFormField), 'DEMO-12345');
    await tap(tester, find.text('Confirmar transferencia verificada'));
    expect(posts, 0);
    expect(find.textContaining('Confirma que verificaste'), findsOneWidget);
  });

  testWidgets(
    'Usa fecha del servidor y muestra éxito solo después de la respuesta',
    (tester) async {
      final pending = Completer<Map<String, dynamic>>();
      Map<String, Object?>? sent;
      await open(tester, (method, path, [body]) async {
        if (method == 'GET') return preview();
        sent = Map.from(body!);
        return pending.future;
      });
      await fill(tester);
      await tester.ensureVisible(
        find.text('Confirmar transferencia verificada'),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirmar transferencia verificada'));
      await tester.pump();
      expect(find.text('Transferencia registrada'), findsNothing);
      expect(sent!['received_on'], '2026-11-24');
      expect(sent!['amount'], 30000);
      expect(sent!.keys.toSet(), {
        'request_id',
        'amount',
        'reference',
        'received_on',
        'verified_received',
      });
      pending.complete(confirmed(sent!));
      await tester.pumpAndSettle();
      expect(find.text('Transferencia registrada'), findsOneWidget);
      expect(find.text('Confirmada por Administración'), findsOneWidget);
    },
  );

  testWidgets(
    'Una respuesta incierta conserva el mismo recibo y cuerpo para reintentar',
    (tester) async {
      final sent = <Map<String, Object?>>[];
      await open(tester, (method, path, [body]) async {
        if (method == 'GET') return preview();
        sent.add(Map.from(body!));
        if (sent.length == 1) throw const TransferFailure(503);
        return confirmed(body);
      });
      await fill(tester);
      await tap(tester, find.text('Confirmar transferencia verificada'));
      expect(find.text('Transferencia registrada'), findsNothing);
      await tap(tester, find.text('Reintentar el mismo registro'));
      expect(sent.length, 2);
      expect(sent[0], sent[1]);
      expect(find.text('Transferencia registrada'), findsOneWidget);
    },
  );

  testWidgets(
    'Denegación nueva limpia el borrador y oculta los datos bancarios y de alumna',
    (tester) async {
      final drafts = <Map<String, Object?>?>[];
      await open(tester, (method, path, [body]) async {
        if (method == 'GET') return preview();
        throw const TransferFailure(403);
      }, remember: drafts.add);
      await fill(tester);
      await tap(tester, find.text('Confirmar transferencia verificada'));
      expect(drafts.last, isNull);
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      expect(find.textContaining('Referencia:'), findsNothing);
      expect(find.textContaining('Ya no tienes autorización'), findsOneWidget);
    },
  );

  testWidgets(
    'Flow pendiente impide ofrecer la confirmación de transferencia',
    (tester) async {
      var posts = 0;
      await open(tester, (method, path, [body]) async {
        if (method == 'POST') posts++;
        return preview(allowed: false);
      });
      expect(find.text('Confirmar transferencia verificada'), findsNothing);
      expect(
        find.textContaining('Hay un intento de Flow pendiente'),
        findsOneWidget,
      );
      expect(posts, 0);
    },
  );

  testWidgets(
    'La consulta del registro solo hace GET y muestra referencia, fecha y responsable',
    (tester) async {
      final methods = <String>[];
      await open(tester, (method, path, [body]) async {
        methods.add(method);
        expect(path, '/api/pagos/transferencias/$transferId/');
        return confirmed({
          'reference': 'DEMO-12345',
          'received_on': '2026-11-24',
        });
      }, receiptId: transferId);
      expect(methods, ['GET']);
      expect(find.text('Referencia: DEMO-12345'), findsOneWidget);
      expect(find.text('Recepción: 24/11/2026'), findsOneWidget);
      expect(find.text('Confirmada por Administración'), findsOneWidget);
    },
  );

  testWidgets(
    'Cerrar durante el envío no convierte una respuesta tardía en confirmación visible',
    (tester) async {
      final pending = Completer<Map<String, dynamic>>();
      Map<String, Object?>? sent;
      await open(tester, (method, path, [body]) async {
        if (method == 'GET') return preview();
        sent = Map.from(body!);
        return pending.future;
      });
      await fill(tester);
      await tester.ensureVisible(
        find.text('Confirmar transferencia verificada'),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirmar transferencia verificada'));
      await tester.pump();
      await tester.tap(find.text('Volver'));
      await tester.pump();
      pending.complete(confirmed(sent!));
      await tester.pumpAndSettle();
      expect(find.byType(BankTransferDialog), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
}
