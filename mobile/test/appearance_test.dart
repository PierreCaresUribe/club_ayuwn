import 'package:club_ayuwn/appearance.dart';
import 'package:club_ayuwn/charge_status_badge.dart';
import 'package:club_ayuwn/club_shell.dart';
import 'package:club_ayuwn/main.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

Future<void> shell(
  WidgetTester tester,
  AppearanceController appearance, {
  required bool desktop,
  Widget Function(ClubModule)? module,
}) async {
  debugDefaultTargetPlatformOverride = desktop
      ? TargetPlatform.windows
      : TargetPlatform.android;
  addTearDown(() => debugDefaultTargetPlatformOverride = null);
  tester.view.physicalSize = desktop
      ? const Size(1280, 900)
      : const Size(412, 915);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    AppearanceScope(
      controller: appearance,
      child: ListenableBuilder(
        listenable: appearance,
        builder: (context, _) => MaterialApp(
          theme: clubTheme(Brightness.light)
              .copyWith(splashFactory: NoSplash.splashFactory),
          darkTheme: clubTheme(Brightness.dark)
              .copyWith(splashFactory: NoSplash.splashFactory),
          themeMode: appearance.mode,
          home: ClubShell(
            role: 'guardian',
            buildModule: module ?? (_) => const Scaffold(),
            onLogout: () {},
            onSessionExpired: () {},
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));
  tearDown(() => debugDefaultTargetPlatformOverride = null);

  test(
    'La última elección se restaura al abrir de nuevo y solo guarda el tema',
    () async {
      final controller = AppearanceController();
      final loading = controller.load();
      final first = controller.setMode(ThemeMode.dark);
      final last = controller.setMode(ThemeMode.light);
      await Future.wait([loading, first, last]);
      expect(controller.mode, ThemeMode.light);
      final preferences = await SharedPreferences.getInstance();
      expect(preferences.getKeys(), {AppearanceController.preferenceKey});
      expect(
        preferences.getString(AppearanceController.preferenceKey),
        'light',
      );
      await controller.setMode(ThemeMode.dark);
      controller.dispose();
      final restored = AppearanceController();
      await restored.load();
      expect(restored.mode, ThemeMode.dark);
      restored.dispose();
    },
  );

  testWidgets(
    'PC cambia directamente sin cerrar el módulo ni borrar su formulario',
    (tester) async {
      final controller = AppearanceController();
      await shell(
        tester,
        controller,
        desktop: true,
        module: (_) {
          return Scaffold(
            appBar: AppBar(title: const Text('Ficha abierta')),
            body: const TextField(
              decoration: InputDecoration(labelText: 'Nombre'),
            ),
          );
        },
      );
      await tester.tap(
        find.descendant(
          of: find.byType(NavigationRail),
          matching: find.text('Mis alumnas'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), 'Emilia Rojas Solís');
      await tester.tap(find.text('Modo oscuro'));
      await tester.pumpAndSettle();
      expect(
        Theme.of(tester.element(find.byType(TextField))).brightness,
        Brightness.dark,
      );
      expect(find.text('Ficha abierta'), findsOneWidget);
      expect(
        tester.widget<TextField>(find.byType(TextField)).controller?.text ??
            tester
                .widget<EditableText>(find.byType(EditableText))
                .controller
                .text,
        'Emilia Rojas Solís',
      );
      await tester.tap(find.text('Modo claro'));
      await tester.pumpAndSettle();
      expect(
        Theme.of(tester.element(find.byType(TextField))).brightness,
        Brightness.light,
      );
      await tester.pumpWidget(const SizedBox.shrink());
      controller.dispose();
      debugDefaultTargetPlatformOverride = null;
    },
  );

  testWidgets(
    'Android cambia desde Más y Configuración sin botón directo en Inicio',
    (tester) async {
      final controller = AppearanceController();
      await shell(tester, controller, desktop: false);
      expect(find.byTooltip('Activar modo oscuro'), findsNothing);
      await tester.tap(
        find.descendant(
          of: find.byType(NavigationBar),
          matching: find.text('Más'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Configuración'));
      await tester.tap(find.text('Configuración'));
      await tester.pumpAndSettle();
      expect(find.text('Apariencia'), findsOneWidget);
      await tester.tap(find.text('Oscuro'));
      await tester.pumpAndSettle();
      expect(
        Theme.of(tester.element(find.byType(SegmentedButton<ThemeMode>)))
            .brightness,
        Brightness.dark,
      );
      final preferences = await SharedPreferences.getInstance();
      expect(preferences.getString(AppearanceController.preferenceKey), 'dark');
      await tester.pumpWidget(const SizedBox.shrink());
      controller.dispose();
      debugDefaultTargetPlatformOverride = null;
    },
  );

  testWidgets(
    'El login real restaura oscuro y cambiar tema conserva lo escrito',
    (tester) async {
      SharedPreferences.setMockInitialValues({
        AppearanceController.preferenceKey: 'dark',
      });
      debugDefaultTargetPlatformOverride = TargetPlatform.windows;
      await tester.pumpWidget(const MyApp());
      await tester.pumpAndSettle();
      final username = find.byType(TextFormField).at(0);
      expect(Theme.of(tester.element(username)).brightness, Brightness.dark);
      await tester.enterText(username, 'cuenta.ficticia');
      final toggle = tester.widget<IconButton>(
        find
            .ancestor(
              of: find.byTooltip('Activar modo claro'),
              matching: find.byType(IconButton),
            )
            .first,
      );
      toggle.onPressed!();
      await tester.pumpAndSettle();
      expect(Theme.of(tester.element(username)).brightness, Brightness.light);
      expect(
        tester.widget<TextFormField>(username).controller!.text,
        'cuenta.ficticia',
      );
      await tester.pumpWidget(const SizedBox.shrink());
      debugDefaultTargetPlatformOverride = null;
    },
  );

  testWidgets('Las etiquetas de cobros conservan texto legible en oscuro', (
    tester,
  ) async {
    for (final status in ['paid', 'pending', 'overdue', 'cancelled']) {
      await tester.pumpWidget(
        MaterialApp(
          theme: clubTheme(Brightness.dark),
          home: Scaffold(
            body: ChargeStatusBadge(status: status, label: status),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final container = tester.widget<Container>(
        find.descendant(
          of: find.byType(ChargeStatusBadge),
          matching: find.byType(Container),
        ),
      );
      final background = (container.decoration! as BoxDecoration).color!;
      final text = tester.widget<Text>(find.text(status));
      final values = [
        background.computeLuminance(),
        text.style!.color!.computeLuminance(),
      ]..sort();
      expect(
        (values.last + 0.05) / (values.first + 0.05),
        greaterThanOrEqualTo(4.5),
      );
    }
  });
}
