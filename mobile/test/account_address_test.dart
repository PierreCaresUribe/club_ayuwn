import 'dart:convert';

import 'package:club_ayuwn/account_registration_page.dart';
import 'package:club_ayuwn/student_identity_fields.dart';
import 'package:club_ayuwn/guardian_contact_dialog.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Widget app(Widget child) => MaterialApp(
  theme: ThemeData(splashFactory: NoSplash.splashFactory),
  home: Scaffold(body: SingleChildScrollView(child: child)),
);

Future<void> tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.tap(target);
  await tester.pumpAndSettle();
}

void main() {
  for (final role in ['guardian', 'teacher']) {
    testWidgets('Alta $role pide celular y admite domicilio y RUN opcionales', (
      tester,
    ) async {
      tester.view.physicalSize = const Size(1000, 1800);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final sent = <Map<String, dynamic>>[];
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: NoSplash.splashFactory),
          home: AccountRegistrationPage(
            accessToken: 'synthetic-account-token',
            role: role,
            clientFactory: () => MockClient((request) async {
              sent.add(jsonDecode(request.body) as Map<String, dynamic>);
              return http.Response('{"detail":"Respuesta simulada"}', 500);
            }),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Nombres'),
        'Paula',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Apellidos'),
        'Vera Soto',
      );
      await tap(tester, find.text('Crear cuenta y código'));
      expect(sent, isEmpty);
      await tester.enterText(
        find.byKey(const ValueKey('guardian-contact-phone')),
        '12345678',
      );
      await tester.enterText(
        find.byKey(const ValueKey('account-address')),
        'Domicilio ficticio 123',
      );
      await tester.enterText(
        find.byKey(const ValueKey('account-run')),
        '6000000-K',
      );
      await tap(tester, find.text('Crear cuenta y código'));
      expect(sent, hasLength(1));
      expect(sent.single['role'], role);
      expect(sent.single['contact_phone'], '+56912345678');
      expect(sent.single['contact_address'], 'Domicilio ficticio 123');
      expect(sent.single['run'], '6000000-K');
      await tester.pumpWidget(const SizedBox());
    });
  }

  testWidgets(
    'Alumna elige sin domicilio, del principal o uno diferente sin copiar datos ocultos',
    (tester) async {
      final values = StudentIdentityControllers();
      final form = GlobalKey<FormState>();
      addTearDown(values.dispose);
      await tester.pumpWidget(
        app(
          Form(
            key: form,
            child: StudentAddressFields(values: values, enabled: true),
          ),
        ),
      );
      expect(values.payload['address_mode'], 'none');
      expect(find.byKey(const ValueKey('student-address')), findsNothing);
      await tap(tester, find.byType(DropdownButtonFormField<String>));
      await tap(tester, find.text('Ingresar un domicilio diferente').last);
      expect(form.currentState!.validate(), isFalse);
      await tester.enterText(
        find.byKey(const ValueKey('student-address')),
        'Domicilio propio ficticio',
      );
      expect(form.currentState!.validate(), isTrue);
      expect(values.payload['address'], 'Domicilio propio ficticio');
      await tap(tester, find.byType(DropdownButtonFormField<String>));
      await tap(tester, find.text('Usar el del apoderado principal').last);
      expect(values.payload['address_mode'], 'guardian');
      expect(values.payload['address'], '');
      expect(find.byKey(const ValueKey('student-address')), findsNothing);
      await tap(tester, find.byType(DropdownButtonFormField<String>));
      await tap(tester, find.text('Sin domicilio registrado').last);
      expect(values.payload['address_mode'], 'none');
      expect(values.payload['address'], '');
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets(
    'Domicilio existente propio sigue visible sin atribuirlo al apoderado',
    (tester) async {
      final values = StudentIdentityControllers()
        ..load({
          'birth_date': '2014-06-10',
          'address': 'Domicilio existente ficticio',
          'run': null,
        });
      addTearDown(values.dispose);
      await tester.pumpWidget(
        app(Form(child: StudentAddressFields(values: values, enabled: true))),
      );
      expect(values.addressMode.text, 'custom');
      expect(find.text('Domicilio existente ficticio'), findsOneWidget);
      expect(values.payload['address'], 'Domicilio existente ficticio');
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets(
    'RUN rechazado permite corregir datos sin repetir el envío inválido',
    (tester) async {
      final sent = <Map<String, Object>>[];
      await tester.pumpWidget(
        app(
          Builder(
            builder: (context) => TextButton(
              onPressed: () => showDialog<int>(
                context: context,
                builder: (_) => GuardianContactDialog(
                  name: 'Natalia Ferrada',
                  load: () async => {
                    'contact_phone': '+56912345678',
                    'contact_address': '',
                    'run': null,
                    'revision': 1,
                  },
                  save: (data) async {
                    sent.add(Map.of(data));
                    throw const GuardianContactFailure(400);
                  },
                ),
              ),
              child: const Text('Abrir'),
            ),
          ),
        ),
      );
      await tap(tester, find.text('Abrir'));
      await tester.enterText(
        find.byKey(const ValueKey('account-run')),
        '12345678-0',
      );
      await tap(tester, find.text('Guardar datos'));
      expect(
        tester
            .widget<TextFormField>(find.byKey(const ValueKey('account-run')))
            .enabled,
        isTrue,
      );
      await tester.enterText(
        find.byKey(const ValueKey('account-run')),
        '6000000-K',
      );
      await tap(tester, find.text('Guardar datos'));
      expect(sent, hasLength(2));
      expect(sent.last['run'], '6000000-K');
      expect(sent.last['request_id'], isNot(sent.first['request_id']));
      await tester.pumpWidget(const SizedBox());
    },
  );
}
