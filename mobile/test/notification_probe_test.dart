import 'dart:async';

import 'package:club_ayuwn/firebase_notification_probe.dart';
import 'package:club_ayuwn/notification_probe_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

class FakeProbe implements NotificationProbe {
  final events = StreamController<void>.broadcast();
  Future<String?> Function()? action;
  int calls = 0;
  @override
  Stream<void> get messages => events.stream;
  @override
  Future<String?> register() {
    calls++;
    return action?.call() ?? Future.value('synthetic-installation-id');
  }
}

Future<void> open(WidgetTester tester, FakeProbe probe) => tester.pumpWidget(
  MaterialApp(
    theme: ThemeData(splashFactory: NoSplash.splashFactory),
    home: NotificationProbePage(probe: probe),
  ),
);
Future<void> prepare(WidgetTester tester) async {
  await tester.tap(find.text('Preparar prueba'));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'No solicita registro automáticamente y espera una acción expresa',
    (tester) async {
      final probe = FakeProbe();
      addTearDown(probe.events.close);
      await open(tester, probe);
      expect(probe.calls, 0);
      expect(find.text('Copiar identificador de prueba'), findsNothing);
      await prepare(tester);
      expect(probe.calls, 1);
      expect(
        find.textContaining('Registro de este dispositivo confirmado'),
        findsOneWidget,
      );
    },
  );
  testWidgets(
    'Solo copia el identificador por acción expresa y no lo muestra en pantalla',
    (tester) async {
      final probe = FakeProbe();
      addTearDown(probe.events.close);
      String? copied;
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform,
        (call) async {
          if (call.method == 'Clipboard.setData')
            copied = (call.arguments as Map)['text'];
          return null;
        },
      );
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          SystemChannels.platform,
          null,
        ),
      );
      await open(tester, probe);
      await prepare(tester);
      expect(copied, isNull);
      expect(find.text('synthetic-installation-id'), findsNothing);
      await tester.tap(find.text('Copiar identificador de prueba'));
      await tester.pumpAndSettle();
      expect(copied, 'synthetic-installation-id');
      expect(find.textContaining('Pégalo solo en Firebase'), findsOneWidget);
    },
  );
  testWidgets(
    'Denegar notificaciones no anuncia registro ni ofrece copiar datos',
    (tester) async {
      final probe = FakeProbe()..action = () async => null;
      addTearDown(probe.events.close);
      await open(tester, probe);
      await prepare(tester);
      expect(
        find.textContaining('notificaciones están desactivadas'),
        findsOneWidget,
      );
      expect(find.text('Copiar identificador de prueba'), findsNothing);
      expect(
        find.textContaining('Registro de este dispositivo confirmado'),
        findsNothing,
      );
    },
  );
  testWidgets(
    'Un fallo conserva un mensaje genérico sin exponer la excepción',
    (tester) async {
      final probe = FakeProbe()
        ..action = () async => throw StateError('private-provider-error');
      addTearDown(probe.events.close);
      await open(tester, probe);
      await prepare(tester);
      expect(
        find.textContaining('No se pudo confirmar el registro'),
        findsOneWidget,
      );
      expect(find.textContaining('private-provider-error'), findsNothing);
      expect(find.text('Copiar identificador de prueba'), findsNothing);
    },
  );
  testWidgets(
    'La recepción en primer plano solo muestra una confirmación genérica',
    (tester) async {
      final probe = FakeProbe();
      addTearDown(probe.events.close);
      await open(tester, probe);
      await prepare(tester);
      probe.events.add(null);
      await tester.pumpAndSettle();
      expect(
        find.text('Mensaje de prueba recibido en esta pantalla.'),
        findsOneWidget,
      );
    },
  );
  testWidgets(
    'Un registro tardío tras abandonar la pantalla no restaura datos ni falla',
    (tester) async {
      final pending = Completer<String?>();
      final probe = FakeProbe()..action = () => pending.future;
      addTearDown(probe.events.close);
      await open(tester, probe);
      await tester.tap(find.text('Preparar prueba'));
      await tester.pump();
      await tester.pumpWidget(const SizedBox.shrink());
      pending.complete('synthetic-installation-id');
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text('Copiar identificador de prueba'), findsNothing);
    },
  );
}
