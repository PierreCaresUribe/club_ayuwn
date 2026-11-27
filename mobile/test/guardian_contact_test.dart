import 'package:club_ayuwn/guardian_contact_dialog.dart';
import 'package:club_ayuwn/guardian_phone_field.dart';
import 'package:club_ayuwn/student_identity_fields.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Widget _app(Widget child) => MaterialApp(
  locale: const Locale('es', 'CL'),
  supportedLocales: const [Locale('es', 'CL')],
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  theme: ThemeData(splashFactory: NoSplash.splashFactory),
  home: Scaffold(body: child),
);

Future<void> _dialog(
  WidgetTester tester,
  Future<Map<String, dynamic>> Function(Map<String, Object>) save,
) async {
  await tester.pumpWidget(
    _app(
      Builder(
        builder: (context) => TextButton(
          onPressed: () => showDialog<int>(
            context: context,
            builder: (_) => GuardianContactDialog(
              name: 'Camila Solís Leiva',
              load: () async => {
                'contact_phone': '+56912345678',
                'revision': 2,
              },
              save: save,
            ),
          ),
          child: const Text('Abrir contacto'),
        ),
      ),
    ),
  );
  await _tap(tester, find.text('Abrir contacto'));
}

void main() {
  testWidgets(
    'Nacimiento abre calendario sin escritura y no solicita celular de la alumna',
    (tester) async {
      final values = StudentIdentityControllers()..birth.text = '2014-06-10';
      addTearDown(values.dispose);
      await tester.pumpWidget(
        _app(
          Form(
            child: StudentIdentityFields(
              values: values,
              enabled: true,
              today: DateTime(2026, 11, 27),
            ),
          ),
        ),
      );
      final field = find.byKey(const ValueKey('student-birth-date'));
      expect(
        tester.widget<TextFormField>(field).controller!.text,
        '2014-06-10',
      );
      expect(
        tester
            .widget<TextField>(
              find.descendant(of: field, matching: find.byType(TextField)),
            )
            .readOnly,
        isTrue,
      );
      expect(find.byKey(const ValueKey('student-contact-phone')), findsNothing);
      expect(values.payload, isNot(contains('contact_phone')));
      await _tap(tester, field);
      final picker = tester.widget<DatePickerDialog>(
        find.byType(DatePickerDialog),
      );
      expect(picker.initialEntryMode, DatePickerEntryMode.calendarOnly);
      expect(
        find.descendant(
          of: find.byType(DatePickerDialog),
          matching: find.byType(TextField),
        ),
        findsNothing,
      );
      await _tap(tester, find.text('Cancelar'));
      expect(values.birth.text, '2014-06-10');
      await _tap(tester, find.byTooltip('Elegir nacimiento'));
      await _tap(tester, find.text('2014').last);
      expect(
        find.textContaining(RegExp('junio', caseSensitive: false)),
        findsAtLeastNWidgets(1),
      );
      expect(find.text('L'), findsOneWidget);
      await _tap(tester, find.text('12').last);
      await _tap(tester, find.text('Seleccionar'));
      expect(values.payload['birth_date'], '2014-06-12');
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets(
    'Celular del apoderado usa prefijo y evita enviar números incompletos',
    (tester) async {
      final controller = TextEditingController();
      final form = GlobalKey<FormState>();
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        _app(
          Form(
            key: form,
            child: GuardianPhoneField(controller: controller, enabled: true),
          ),
        ),
      );
      expect(form.currentState!.validate(), isFalse);
      controller.text = '1234 5678';
      await tester.pump();
      expect(form.currentState!.validate(), isTrue);
      expect(guardianPhonePayload(controller.text), '+5691234 5678');
      expect(find.text('+56 9 '), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets(
    'Contacto carga versión y guarda celular en la cuenta del apoderado',
    (tester) async {
      Map<String, Object>? sent;
      await _dialog(tester, (data) async {
        sent = Map.of(data);
        return {'contact_phone': '+56987654321', 'revision': 3};
      });
      await tester.enterText(
        find.byKey(const ValueKey('guardian-contact-phone')),
        '87654321',
      );
      await _tap(tester, find.text('Guardar datos'));
      expect(sent!['contact_phone'], '+56987654321');
      expect(sent!['revision'], 2);
      expect(find.byType(GuardianContactDialog), findsNothing);
    },
  );

  testWidgets('Reintento incierto conserva identificador y contacto original', (
    tester,
  ) async {
    final sent = <Map<String, Object>>[];
    await _dialog(tester, (data) async {
      sent.add(Map.of(data));
      if (sent.length == 1) throw Exception('synthetic offline');
      return {'contact_phone': '+56912345678', 'revision': 3};
    });
    await _tap(tester, find.text('Guardar datos'));
    expect(
      tester
          .widget<TextFormField>(
            find.byKey(const ValueKey('guardian-contact-phone')),
          )
          .enabled,
      isFalse,
    );
    await _tap(tester, find.text('Reintentar guardado'));
    expect(sent, hasLength(2));
    expect(sent[1], sent[0]);
  });

  testWidgets('Conflicto de contacto exige recargar y no anuncia éxito', (
    tester,
  ) async {
    await _dialog(tester, (_) async => throw const GuardianContactFailure(409));
    await _tap(tester, find.text('Guardar datos'));
    expect(
      find.text('El contacto cambió. Recarga antes de guardar.'),
      findsOneWidget,
    );
    expect(find.text('Guardar datos'), findsNothing);
    await _tap(tester, find.text('Recargar contacto'));
    expect(find.text('Guardar datos'), findsOneWidget);
  });
}
