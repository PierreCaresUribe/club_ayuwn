import 'dart:convert';

import 'package:club_ayuwn/attendance_page.dart';
import 'package:club_ayuwn/student_progress_page.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _session = '00000000-0000-4000-8000-000000000001';
http.Response _json(Object body) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  200,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
void main() {
  testWidgets(
    'Un aviso junto a Ausente no convierte la marca en Presente ni muestra motivo',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(splashFactory: InkRipple.splashFactory),
          home: AttendancePage(
            accessToken: 'synthetic-token',
            sessionId: _session,
            clientFactory: () => MockClient(
              (request) async => _json({
                'session': {
                  'id': _session,
                  'revision': 1,
                  'group_name': 'Grupo Mañana',
                  'starts_at_display': '22/11/2026 17:00:00',
                },
                'can_confirm': false,
                'confirmed': true,
                'message': 'Asistencia confirmada.',
                'records': [
                  {
                    'id': '00000000-0000-4000-8000-000000000002',
                    'student_id': 1,
                    'display_name': 'Emilia Rojas Solís',
                    'status': 'absent',
                    'revision': 0,
                    'can_correct': false,
                    'author_name': 'Natalia Ferrada Rivas',
                    'updated_by_name': 'Natalia Ferrada Rivas',
                    'updated_at_display': '22/11/2026 17:10:00',
                    'absence_notice_count': 1,
                    'absence_notice_state': 'applicable',
                    'absence_notice_message': 'Aviso asociado a ausencia registrada; la marca sigue siendo Ausente.',
                    'absence_notices': [
                      {
                        'id': 'notice-id',
                        'author_name': 'Camila Solís Leiva',
                        'reported_at_display': '22/11/2026 15:00:00',
                        'timing_name': 'Aviso del mismo día',
                        'periods': [
                          {
                            'from_date_display': '22/11/2026',
                            'to_date_display': '22/11/2026',
                          },
                        ],
                      },
                    ],
                  },
                ],
              }),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Ausente'), findsOneWidget);
      expect(find.text('Presente'), findsNothing);
      expect(find.text('Avisos de ausencia: 1'), findsOneWidget);
      expect(
        find.textContaining('la marca sigue siendo Ausente'),
        findsOneWidget,
      );
      expect(find.textContaining('Motivo:'), findsNothing);
      expect(find.text('Corregir'), findsNothing);
    },
  );
  testWidgets(
    'Indicador de aviso conserva el porcentaje y enlaza su consulta',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          home: StudentProgressPage(
            accessToken: 'synthetic-token',
            studentId: 1,
            clientFactory: () => MockClient(
              (request) async => _json({
                'student': {
                  'id': 1,
                  'display_name': 'Emilia Rojas Solís',
                  'category_name': 'Preparación',
                  'group_name': 'Grupo Mañana',
                },
                'period': {
                  'from_date': '2026-11-01',
                  'to_date': '2026-11-22',
                  'today': '2026-11-22',
                },
                'count': 1,
                'next': null,
                'consulted_at_display': '22/11/2026 18:00:00',
                'summary': {
                  'present': 0,
                  'absent': 1,
                  'pending': 0,
                  'cancelled': 0,
                  'future': 0,
                  'review': 0,
                  'numerator': 0,
                  'denominator': 1,
                  'percentage': '0.0',
                  'formula': 'Presentes / (presentes + ausentes) × 100',
                  'scope_name': 'Clases elegibles de esta alumna',
                  'exclusions': 'Se excluyen canceladas y pendientes.',
                },
                'results': [
                  {
                    'id': _session,
                    'group_name': 'Grupo Mañana',
                    'starts_at_display': '22/11/2026 17:00:00',
                    'ends_at_display': '22/11/2026 18:00:00',
                    'status': 'absent',
                    'status_name': 'Ausente',
                    'included_in_percentage': true,
                    'has_absence_notice': true,
                  },
                ],
              }),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('0 de 1 clases confirmadas (0,0 %).'), findsOneWidget);
      expect(
        find.text('Hay aviso de ausencia. No cambia la marca docente.'),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('progress-absence-notices')),
        findsOneWidget,
      );
    },
  );
}
