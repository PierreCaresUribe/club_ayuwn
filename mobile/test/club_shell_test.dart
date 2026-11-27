import 'dart:async';
import 'dart:convert';

import 'package:club_ayuwn/club_shell.dart';
import 'package:club_ayuwn/main.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void _size(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> _shell(
  WidgetTester tester, {
  String role = 'super_admin',
  Widget Function(ClubModule)? module,
  VoidCallback? expire,
  Size size = const Size(412, 915),
}) async {
  _size(tester, size);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(splashFactory: NoSplash.splashFactory),
      home: ClubShell(
        role: role,
        buildModule: module ?? (item) => _TestModule(item.name),
        onLogout: () {},
        onSessionExpired: expire ?? () {},
      ),
    ),
  );
  await tester.pumpAndSettle();
}

class _TestModule extends StatefulWidget {
  const _TestModule(this.label, {this.onCreate});
  final String label;
  final VoidCallback? onCreate;

  @override
  State<_TestModule> createState() => _TestModuleState();
}

class _TestModuleState extends State<_TestModule> {
  @override
  void initState() {
    super.initState();
    widget.onCreate?.call();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text('Módulo ${widget.label}')),
    body: Column(
      children: [
        const TextField(
          decoration: InputDecoration(labelText: 'Borrador privado'),
        ),
        TextButton(
          onPressed: () => Navigator.of(context).push<void>(
            MaterialPageRoute(
              builder: (_) => Scaffold(
                appBar: AppBar(title: const Text('Detalle privado')),
                body: const Text('Información de la ficha'),
              ),
            ),
          ),
          child: const Text('Abrir detalle'),
        ),
        TextButton(
          onPressed: () => Navigator.of(context).pop(true),
          child: const Text('Simular caducidad'),
        ),
      ],
    ),
  );
}

Future<void> _destination(WidgetTester tester, String label) async {
  await tester.tap(
    find.descendant(of: find.byType(NavigationBar), matching: find.text(label)),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'La barra permanece en módulos y detalles; Atrás vuelve dentro de la app',
    (tester) async {
      await _shell(tester);
      await _destination(tester, 'Alumnas');
      expect(find.text('Módulo students'), findsOneWidget);
      await tester.tap(find.text('Abrir detalle'));
      await tester.pumpAndSettle();
      expect(find.text('Detalle privado'), findsOneWidget);
      expect(find.byType(NavigationBar), findsOneWidget);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.text('Módulo students'), findsOneWidget);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.text('Tu club, en un solo lugar'), findsOneWidget);
      expect(
        tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex,
        0,
      );
    },
  );

  testWidgets(
    'Cambiar de sección destruye el borrador y vuelve a consultar el módulo',
    (tester) async {
      var visits = 0;
      await _shell(
        tester,
        module: (item) => _TestModule(
          item.name,
          onCreate: () {
            if (item == ClubModule.students) visits++;
          },
        ),
      );
      await _destination(tester, 'Alumnas');
      await tester.enterText(
        find.byType(TextField),
        'Dato que no debe conservarse',
      );
      // Hide the keyboard as a user would before touching bottom navigation.
      tester.testTextInput.hide();
      await tester.pumpAndSettle();
      await _destination(tester, 'Avisos');
      expect(find.text('Módulo notices'), findsOneWidget);
      await _destination(tester, 'Alumnas');
      expect(visits, 2);
      expect(
        tester.widget<EditableText>(find.byType(EditableText)).controller.text,
        isEmpty,
      );
      expect(find.text('Dato que no debe conservarse'), findsNothing);
      expect(
        tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex,
        1,
      );
    },
  );

  testWidgets(
    'Redimensionar conserva la ruta y el menú lateral permite navegar',
    (tester) async {
      var visits = 0;
      await _shell(
        tester,
        module: (item) => _TestModule(item.name, onCreate: () => visits++),
      );
      await _destination(tester, 'Alumnas');
      await tester.tap(find.text('Abrir detalle'));
      await tester.pumpAndSettle();
      tester.view.physicalSize = const Size(1280, 900);
      await tester.pumpAndSettle();
      expect(find.byType(NavigationBar), findsNothing);
      expect(find.byType(NavigationRail), findsOneWidget);
      expect(find.text('Detalle privado'), findsOneWidget);
      expect(visits, 1);
      await tester.tap(
        find.descendant(
          of: find.byType(NavigationRail),
          matching: find.text('Avisos'),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Módulo notices'), findsOneWidget);
      expect(find.text('Detalle privado'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  for (final role in ['guardian', 'teacher', 'super_admin', 'unknown']) {
    testWidgets('Las secciones respetan el rol $role', (tester) async {
      await _shell(tester, role: role);
      final nav = tester.widget<NavigationBar>(find.byType(NavigationBar));
      final labels = nav.destinations
          .cast<NavigationDestination>()
          .map((item) => item.label)
          .toList();
      expect(labels.contains('Mis cobros'), role == 'guardian');
      expect(labels.contains('Gestión'), role == 'super_admin');
      expect(
        labels.contains('Actividad'),
        role == 'teacher' || role == 'super_admin',
      );
      if (role == 'unknown') expect(labels, ['Inicio', 'Más']);
      await _destination(tester, role == 'super_admin' ? 'Gestión' : 'Más');
      expect(
        find.text('Cuentas y acceso'),
        role == 'super_admin' ? findsOneWidget : findsNothing,
      );
      expect(
        find.text('Tarifas mensuales'),
        role == 'super_admin' ? findsOneWidget : findsNothing,
      );
      if (role == 'super_admin') {
        await tester.tap(find.text('Tarifas mensuales'));
        await tester.pumpAndSettle();
        expect(find.text('Módulo tariffs'), findsOneWidget);
      }
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('La caducidad de un módulo se comunica al dueño de la sesión', (
    tester,
  ) async {
    var expirations = 0;
    await _shell(tester, expire: () => expirations++);
    await _destination(tester, 'Alumnas');
    await tester.tap(find.text('Simular caducidad'));
    await tester.pumpAndSettle();
    expect(expirations, 1);
  });

  testWidgets('Una pantalla estrecha con texto ampliado no desborda', (
    tester,
  ) async {
    await _shell(tester, size: const Size(320, 640));
    tester.platformDispatcher.textScaleFactorTestValue = 1.5;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    await _destination(tester, 'Gestión');
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Un 401 real del módulo elimina navegación, datos y diálogos de la cuenta',
    (tester) async {
      _size(tester, const Size(412, 915));
      final pending = Completer<http.Response>();
      final rootKey = GlobalKey<NavigatorState>();
      await tester.pumpWidget(
        MaterialApp(
          navigatorKey: rootKey,
          theme: ThemeData(splashFactory: NoSplash.splashFactory),
          home: LoginPage(
            noticePollInterval: Duration.zero,
            clientFactory: () => MockClient((request) async {
              if (request.url.path == '/api/avisos/no-leidos/')
                return http.Response('{"unread_count":0}', 200);
              if (request.url.path == '/api/auth/login/') {
                return http.Response(
                  jsonEncode({
                    'access': 'test-only-session',
                    'role': 'guardian',
                  }),
                  200,
                );
              }
              if (request.url.path == '/api/auth/logout/')
                return http.Response('', 204);
              if (request.url.path == '/api/avisos/') return pending.future;
              if (request.url.path == '/api/avisos/opciones/')
                return http.Response('{}', 401);
              throw StateError('Unexpected request ${request.url.path}');
            }),
          ),
        ),
      );
      await tester.enterText(
        find.byType(TextFormField).at(0),
        'cuenta.ficticia',
      );
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'Contraseña ficticia',
      );
      await tester.tap(find.text('Iniciar sesión'));
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(NavigationBar),
          matching: find.text('Avisos'),
        ),
      );
      await tester.pump();
      unawaited(
        showDialog<void>(
          context: rootKey.currentContext!,
          builder: (_) =>
              const AlertDialog(title: Text('Diálogo de la cuenta anterior')),
        ),
      );
      await tester.pump();
      pending.complete(http.Response('{}', 401));
      await tester.pumpAndSettle();
      expect(find.byType(ClubShell), findsNothing);
      expect(find.text('Diálogo de la cuenta anterior'), findsNothing);
      expect(find.text('Iniciar sesión'), findsOneWidget);
      expect(
        find.text('Tu sesión ya no es válida. Vuelve a iniciar sesión.'),
        findsOneWidget,
      );
      for (final field in tester.widgetList<TextFormField>(
        find.byType(TextFormField),
      )) {
        expect(field.controller!.text, isEmpty);
      }
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.byType(ClubShell), findsNothing);
    },
  );
}
