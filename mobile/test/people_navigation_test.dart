import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:club_ayuwn/people_page.dart';
import 'package:club_ayuwn/club_shell.dart';
import 'package:club_ayuwn/appearance.dart';
import 'package:club_ayuwn/student_detail_page.dart';
import 'package:club_ayuwn/student_progress_page.dart';
import 'package:club_ayuwn/evaluations_page.dart';
import 'package:club_ayuwn/category_progress_page.dart';
import 'package:club_ayuwn/student_group_periods_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart' show FontLoader;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response jsonReply(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

Map<String, dynamic> detail([int id = 1]) => {
  'id': id,
  'display_name': id == 1 ? 'Emilia Rojas Solís' : 'Martina Rojas Solís',
  'group_id': 1,
  'group_name': 'Grupo Mañana',
  'category': 'INTERMEDIO',
  'category_name': 'Intermedio',
  'revision': 0,
  'is_withdrawn': false,
  'current_enrollment': {
    'id': '00000000-0000-4000-8000-000000000001',
    'status': 'habilitada',
    'status_name': 'Habilitada',
  },
  'profile': {
    'birth_date': '2014-06-10',
    'address': '',
    'address_mode': 'none',
    'run': null,
  },
};
Object studentList() => {
  'count': 1,
  'next': null,
  'groups': [
    {'id': 1, 'name': 'Grupo Mañana'},
  ],
  'results': [
    {
      'id': 1,
      'display_name': 'Emilia Rojas Solís',
      'group_name': 'Grupo Mañana',
      'category_name': 'Intermedio',
      'is_withdrawn': false,
    },
  ],
};
Object progress() => {
  'student': {
    'id': 1,
    'display_name': 'Emilia Rojas Solís',
    'category_name': 'Intermedio',
    'group_name': 'Grupo Mañana',
  },
  'period': {
    'from_date': '2026-11-01',
    'to_date': '2026-11-29',
    'today': '2026-11-29',
  },
  'summary': {
    'present': 0,
    'absent': 0,
    'pending': 0,
    'cancelled': 0,
    'future': 0,
    'review': 0,
    'numerator': 0,
    'denominator': 0,
    'percentage': null,
    'formula': 'Presentes / registros confirmados',
    'exclusions': 'Sin clases canceladas',
    'scope_name': 'Alumna autorizada',
  },
  'count': 0,
  'next': null,
  'results': [],
  'consulted_at_display': '29/11/2026 12:00:00',
};

Future<http.Response> normal(http.Request request) async {
  expect(request.headers['Authorization'], 'Bearer test-session');
  switch (request.url.path) {
    case '/api/alumnas/':
      return jsonReply(studentList());
    case '/api/accounts/':
      return jsonReply({'count': 0, 'next': null, 'results': []});
    case '/api/alumnas/1/':
      return jsonReply(detail());
    case '/api/alumnas/2/':
      return jsonReply(detail(2));
    case '/api/alumnas/1/progreso/':
      return jsonReply(progress());
    case '/api/alumnas/1/evaluaciones/':
      return jsonReply({
        'student': {
          'id': 1,
          'display_name': 'Emilia Rojas Solís',
          'revision': 0,
        },
        'count': 0,
        'next': null,
        'results': [],
        'can_create': false,
        'today': '2026-11-29',
      });
    case '/api/alumnas/1/categoria/':
      return jsonReply({
        'student': detail(),
        'count': 0,
        'next': null,
        'results': [],
        'can_change': false,
        'categories': [
          {'code': 'INICIO', 'name': 'Inicio'},
          {'code': 'INTERMEDIO', 'name': 'Intermedio'},
        ],
      });
    case '/api/alumnas/1/historial/':
      return jsonReply({
        'student': {'id': 1, 'display_name': 'Emilia Rojas Solís'},
        'count': 0,
        'next': null,
        'results': [],
        'time_zone_label': 'Santiago de Chile',
      });
    case '/api/alumnas/1/periodos-grupo/':
      return jsonReply({
        'student': {'id': 1, 'display_name': 'Emilia Rojas Solís'},
        'count': 0,
        'next': null,
        'results': [],
      });
    default:
      throw StateError('Unexpected request ${request.url.path}');
  }
}

bool _previewFontsLoaded = false;

Future<void> open(
  WidgetTester tester,
  Widget child, {
  Size size = const Size(412, 915),
  double scale = 1,
}) async {
  final fontPath = Platform.environment['CLUB_SCREENSHOT_FONT'];
  if (fontPath != null && !_previewFontsLoaded) {
    await tester.runAsync(() async {
      final text = FontLoader('ClubPreview')
        ..addFont(
          File(fontPath)
              .readAsBytes()
              .then((bytes) => bytes.buffer.asByteData()),
        );
      await text.load();
      final iconPath = Platform.environment['CLUB_SCREENSHOT_ICONS'];
      if (iconPath != null) {
        final icons = FontLoader('MaterialIcons')
          ..addFont(
            File(iconPath)
                .readAsBytes()
                .then((bytes) => bytes.buffer.asByteData()),
          );
        await icons.load();
      }
    });
    _previewFontsLoaded = true;
  }
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: clubTheme(Brightness.light).copyWith(
        splashFactory: NoSplash.splashFactory,
        textTheme: clubTheme(Brightness.light).textTheme
            .apply(fontFamily: fontPath == null ? null : 'ClubPreview'),
      ),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(scale)),
        child: child!,
      ),
      home: child,
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> tap(WidgetTester tester, String text) async {
  final target = find.text(text).first;
  await tester.ensureVisible(target);
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> capture(WidgetTester tester, String name) async {
  final folder = Platform.environment['CLUB_SCREENSHOT_DIR'];
  if (folder == null) return;
  await tester.runAsync(() async {
    final boundary = tester.firstRenderObject<RenderRepaintBoundary>(
      find.byType(RepaintBoundary),
    );
    final image = await boundary.toImage(pixelRatio: 1);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    await File('$folder/$name.png').writeAsBytes(bytes!.buffer.asUint8List());
    image.dispose();
  });
}

void main() {
  centeringCases();
  testWidgets(
    'Personas reúne las tres listas y solo solicita la pestaña visible',
    (tester) async {
      final requests = <String>[];
      await open(
        tester,
        PeoplePage(
          accessToken: 'test-session',
          clientFactory: () => MockClient((r) async {
            requests.add(r.url.toString());
            return normal(r);
          }),
        ),
      );
      expect(find.text('Emilia Rojas Solís'), findsOneWidget);
      expect(requests.any((r) => r.contains('/api/accounts/')), false);
      expect(find.byType(PopupMenuButton<String>), findsNothing);
      await capture(tester, 'people-mobile');
      await tap(tester, 'Apoderados');
      expect(find.text('Crear apoderado'), findsOneWidget);
      expect(requests.last, contains('role=guardian'));
      expect(find.text('Emilia Rojas Solís'), findsNothing);
      await tap(tester, 'Docentes');
      expect(find.text('Crear docente'), findsOneWidget);
      expect(requests.last, contains('role=teacher'));
      expect(find.text('Administración'), findsNothing);
      expect(find.text('Súper Administrador'), findsNothing);
    },
  );

  testWidgets(
    'Tocar una alumna abre su ficha sin cargar seguimiento ni historiales',
    (tester) async {
      final requests = <String>[];
      await open(
        tester,
        PeoplePage(
          accessToken: 'test-session',
          clientFactory: () => MockClient((r) async {
            requests.add(r.url.path);
            return normal(r);
          }),
        ),
      );
      await tap(tester, 'Emilia Rojas Solís');
      expect(find.byType(StudentDetailPage), findsOneWidget);
      expect(find.text('Ficha de alumna'), findsOneWidget);
      expect(find.text('10/06/2014'), findsOneWidget);
      expect(requests, ['/api/alumnas/', '/api/alumnas/1/']);
      await capture(tester, 'student-profile-mobile');
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.byType(StudentDetailPage), findsNothing);
      expect(find.text('Emilia Rojas Solís'), findsOneWidget);
    },
  );

  testWidgets(
    'Seguimiento integra asistencia y evaluaciones; historial integra períodos',
    (tester) async {
      final requests = <String>[];
      await open(
        tester,
        StudentDetailPage(
          accessToken: 'test-session',
          studentId: 1,
          canManage: true,
          clientFactory: () => MockClient((r) async {
            requests.add(r.url.path);
            return normal(r);
          }),
        ),
      );
      await tap(tester, 'Seguimiento');
      expect(find.byType(StudentProgressPage), findsOneWidget);
      expect(find.byType(AppBar), findsOneWidget);
      expect(requests.last, '/api/alumnas/1/progreso/');
      await tap(tester, 'Evaluaciones');
      expect(find.byType(EvaluationsPage), findsOneWidget);
      expect(find.text('Registrar evaluación'), findsNothing);
      expect(requests.last, '/api/alumnas/1/evaluaciones/');
      await tap(tester, 'Categoría');
      expect(find.byType(CategoryProgressPage), findsOneWidget);
      expect(requests.last, '/api/alumnas/1/categoria/');
      await tap(tester, 'Historial');
      expect(requests.last, '/api/alumnas/1/historial/');
      await tap(tester, 'Grupos');
      expect(find.byType(StudentGroupPeriodsPage), findsOneWidget);
      expect(requests.last, '/api/alumnas/1/periodos-grupo/');
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Consulta docente o apoderada no construye secciones administrativas',
    (tester) async {
      final requests = <String>[];
      await open(
        tester,
        StudentDetailPage(
          accessToken: 'test-session',
          studentId: 1,
          canManage: false,
          clientFactory: () => MockClient((r) async {
            requests.add(r.url.path);
            return normal(r);
          }),
        ),
      );
      expect(find.text('Historial'), findsNothing);
      expect(find.text('10/06/2014'), findsNothing);
      expect(find.text('Editar ficha y matrícula'), findsNothing);
      expect(find.text('Apoderados y facultades'), findsNothing);
      expect(find.text('Acceso de la alumna a la app'), findsNothing);
      await tap(tester, 'Seguimiento');
      expect(
        requests.any(
          (r) =>
              r.contains('historial') ||
              r.contains('periodos-grupo') ||
              r.contains('cuenta'),
        ),
        false,
      );
    },
  );

  testWidgets('Una denegación al cambiar sección borra los datos previos', (
    tester,
  ) async {
    var denied = false;
    await open(
      tester,
      StudentDetailPage(
        accessToken: 'test-session',
        studentId: 1,
        canManage: true,
        clientFactory: () =>
            MockClient((r) async => denied ? jsonReply({}, 403) : normal(r)),
      ),
    );
    expect(find.text('Emilia Rojas Solís'), findsOneWidget);
    denied = true;
    await tap(tester, 'Seguimiento');
    expect(find.text('Emilia Rojas Solís'), findsNothing);
    expect(
      find.text('Tu cuenta no tiene permiso para consultar esta ficha.'),
      findsOneWidget,
    );
    expect(find.byType(StudentProgressPage), findsNothing);
  });

  testWidgets('Un 401 de la ficha se propaga hasta la entrada de Personas', (
    tester,
  ) async {
    bool? expired;
    await open(
      tester,
      Builder(
        builder: (context) => Scaffold(
          body: TextButton(
            onPressed: () async {
              expired = await Navigator.of(context).push<bool>(
                MaterialPageRoute(
                  builder: (_) => PeoplePage(
                    accessToken: 'test-session',
                    clientFactory: () => MockClient(
                      (r) async => r.url.path == '/api/alumnas/1/'
                          ? jsonReply({}, 401)
                          : normal(r),
                    ),
                  ),
                ),
              );
            },
            child: const Text('Abrir personas'),
          ),
        ),
      ),
    );
    await tap(tester, 'Abrir personas');
    await tap(tester, 'Emilia Rojas Solís');
    expect(expired, true);
    expect(find.byType(PeoplePage), findsNothing);
  });

  testWidgets('Cambiar de identidad descarta una respuesta antigua pendiente', (
    tester,
  ) async {
    final pending = Completer<http.Response>();
    final factory = () => MockClient(
      (r) async => r.url.path == '/api/alumnas/1/' ? pending.future : normal(r),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: StudentDetailPage(
          key: const ValueKey('same-state'),
          accessToken: 'test-session',
          studentId: 1,
          canManage: true,
          clientFactory: factory,
        ),
      ),
    );
    await tester.pump();
    await tester.pumpWidget(
      MaterialApp(
        home: StudentDetailPage(
          key: const ValueKey('same-state'),
          accessToken: 'test-session',
          studentId: 2,
          canManage: false,
          clientFactory: factory,
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Martina Rojas Solís'), findsOneWidget);
    pending.complete(jsonReply(detail()));
    await tester.pumpAndSettle();
    expect(find.text('Emilia Rojas Solís'), findsNothing);
    expect(find.text('Historial'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  for (final size in [const Size(320, 740), const Size(1280, 900)]) {
    testWidgets(
      'Personas y ficha se adaptan a ${size.width} con texto ampliado',
      (tester) async {
        await open(
          tester,
          PeoplePage(
            accessToken: 'test-session',
            clientFactory: () => MockClient(normal),
          ),
          size: size,
          scale: 1.4,
        );
        expect(tester.takeException(), isNull);
        await tap(tester, 'Emilia Rojas Solís');
        expect(tester.takeException(), isNull);
        await capture(
          tester,
          size.width > 900
              ? 'student-profile-desktop'
              : 'student-profile-large-text',
        );
      },
    );
  }
}

void centeringCases() {
  for (final platform in [TargetPlatform.android, TargetPlatform.windows]) {
    testWidgets(
      'Selector centrado sobre el formulario con navegación en $platform',
      (tester) async {
        final desktop = platform == TargetPlatform.windows;
        await open(
          tester,
          ClubShell(
            role: 'super_admin',
            onLogout: () {},
            onSessionExpired: () {},
            buildModule: (module) => module == ClubModule.people
                ? PeoplePage(
                    accessToken: 'test-session',
                    clientFactory: () => MockClient(normal),
                    assignmentBuilder: (_) =>
                        const Scaffold(body: Text('Asignaciones')),
                  )
                : const Scaffold(body: Text('Otro módulo')),
          ),
          size: desktop ? const Size(1280, 900) : const Size(412, 915),
        );
        await tap(tester, 'Personas');
        await tap(tester, 'Docentes');
        final selector = find.byType(SegmentedButton<int>).first;
        final form = find
            .ancestor(
              of: find.text('Crear docente'),
              matching: find.byWidgetPredicate(
                (widget) => widget is FilledButton,
              ),
            )
            .first;
        final selectorX = tester.getCenter(selector).dx;
        final formX = tester.getCenter(form).dx;
        expect(
          (selectorX - formX).abs(),
          lessThan(1.0),
          reason: 'El selector debe compartir el centro del formulario, incluido el menú lateral.',
        );
        expect(tester.takeException(), isNull);
        await capture(
          tester,
          desktop ? 'people-desktop-rail' : 'people-mobile-bar',
        );
      },
      variant: TargetPlatformVariant({platform}),
    );
  }
}
