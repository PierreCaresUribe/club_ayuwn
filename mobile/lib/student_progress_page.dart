import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'attendance_page.dart';
import 'category_progress_page.dart';
import 'evaluations_page.dart';
import 'absence_notices_page.dart';

const _states = [
  'present',
  'absent',
  'pending',
  'cancelled',
  'future',
  'review',
];
String _date(String value) => value.split('-').reversed.join('/');
String _iso(DateTime value) =>
    '${value.year.toString().padLeft(4, '0')}-${value.month.toString().padLeft(2, '0')}-${value.day.toString().padLeft(2, '0')}';

class StudentProgressPage extends StatefulWidget {
  const StudentProgressPage({
    super.key,
    required this.accessToken,
    required this.studentId,
    this.clientFactory,
    this.embedded = false,
  });
  final String accessToken;
  final int studentId;
  final http.Client Function()? clientFactory;
  final bool embedded;
  @override
  State<StudentProgressPage> createState() => _StudentProgressPageState();
}

class _StudentProgressPageState extends State<StudentProgressPage> {
  late final http.Client _client;
  Map<String, dynamic>? _student, _summary;
  List<Map<String, dynamic>> _rows = [];
  String? _from, _to, _today, _consulted, _error;
  int _page = 1;
  bool _busy = false, _loaded = false, _next = false;
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load(1);
  }

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }

  Future<void> _load(int page, {String? from, String? to}) async {
    if (_busy) return;
    final selectedFrom = from ?? _from, selectedTo = to ?? _to;
    setState(() {
      _busy = true;
      _loaded = false;
      _student = null;
      _summary = null;
      _rows = [];
      _consulted = null;
      _error = null;
    });
    try {
      final path = Uri(
        path: '/api/alumnas/${widget.studentId}/progreso/',
        queryParameters: {
          'page': '$page',
          if (selectedFrom != null) 'from_date': selectedFrom,
          if (selectedTo != null) 'to_date': selectedTo,
        },
      ).toString();
      final request = http.Request('GET', apiUri(path))
        ..followRedirects = false
        ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
      final response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 20));
      if (!mounted) return;
      if (response.statusCode == 401) {
        Navigator.pop(context, true);
        return;
      }
      if (response.statusCode != 200) {
        setState(
          () => _error = response.statusCode == 403
              ? 'Tu cuenta no tiene permiso para consultar el progreso de esta alumna.'
              : response.statusCode == 400
              ? 'Revisa las fechas: el período puede abarcar hasta 366 días.'
              : 'No se pudo actualizar el progreso. Vuelve a intentar.',
        );
        return;
      }
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is! Map<String, dynamic> ||
          body['student'] is! Map ||
          body['student']['id'] != widget.studentId ||
          body['student']['display_name'] is! String ||
          body['period'] is! Map ||
          body['summary'] is! Map ||
          body['results'] is! List ||
          body['count'] is! int ||
          body['consulted_at_display'] is! String ||
          (body['next'] != null && body['next'] is! String))
        throw const FormatException();
      final summary = Map<String, dynamic>.from(body['summary']);
      if (_states.any(
            (key) => summary[key] is! int || (summary[key] as int) < 0,
          ) ||
          summary['numerator'] != summary['present'] ||
          summary['denominator'] != summary['present'] + summary['absent'] ||
          (summary['denominator'] == 0
              ? summary['percentage'] != null
              : summary['percentage'] is! String) ||
          [
            'formula',
            'exclusions',
            'scope_name',
          ].any((key) => summary[key] is! String) ||
          _states.fold<int>(0, (total, key) => total + (summary[key] as int)) !=
              body['count'])
        throw const FormatException();
      for (final key in ['from_date', 'to_date', 'today']) {
        if (body['period'][key] is! String ||
            DateTime.tryParse(body['period'][key]) == null)
          throw const FormatException();
      }
      final rows = <Map<String, dynamic>>[];
      for (final row in body['results']) {
        if (row is! Map<String, dynamic> ||
            !_states.contains(row['status']) ||
            row['id'] is! String ||
            [
              'group_name',
              'starts_at_display',
              'ends_at_display',
              'status_name',
            ].any((key) => row[key] is! String) ||
            row['included_in_percentage'] is! bool)
          throw const FormatException();
        rows.add(row);
      }
      setState(() {
        _student = Map<String, dynamic>.from(body['student']);
        _summary = summary;
        _rows = rows;
        _from = body['period']['from_date'];
        _to = body['period']['to_date'];
        _today = body['period']['today'];
        _consulted = body['consulted_at_display'];
        _page = page;
        _next = body['next'] != null;
        _loaded = true;
      });
    } on TimeoutException {
      if (mounted)
        setState(
          () => _error = 'El servidor tardó demasiado. No hay datos actualizados; vuelve a intentar.',
        );
    } on http.ClientException {
      if (mounted)
        setState(
          () => _error = 'No se pudo conectar. No hay datos actualizados; vuelve a intentar.',
        );
    } on FormatException {
      if (mounted)
        setState(() => _error = 'La respuesta del servidor no es válida.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _selectPeriod(String value) async {
    if (_busy || _today == null) return;
    final today = DateTime.parse(_today!);
    if (value == 'month') {
      await _load(
        1,
        from: _iso(DateTime(today.year, today.month, 1)),
        to: _today,
      );
      return;
    }
    if (value == 'recent') {
      await _load(
        1,
        from: _iso(DateTime(today.year, today.month, today.day - 29)),
        to: _today,
      );
      return;
    }
    final selected = await showDateRangePicker(
      context: context,
      firstDate: DateTime(1900),
      lastDate: DateTime(today.year, today.month, today.day + 365),
      initialDateRange: DateTimeRange(
        start: DateTime.parse(_from!),
        end: DateTime.parse(_to!),
      ),
    );
    if (!mounted || selected == null) return;
    final calendarDays =
        DateTime.utc(selected.end.year, selected.end.month, selected.end.day)
            .difference(
              DateTime.utc(
                selected.start.year,
                selected.start.month,
                selected.start.day,
              ),
            )
            .inDays;
    if (calendarDays > 365) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Selecciona un período de hasta 366 días.'),
        ),
      );
      return;
    }
    await _load(1, from: _iso(selected.start), to: _iso(selected.end));
  }

  Future<void> _open(Widget page) async {
    final expired = await Navigator.push<bool>(
      context,
      MaterialPageRoute(builder: (_) => page),
    );
    if (!mounted) return;
    if (expired == true) {
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final summary = _summary;
    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: widget.embedded
          ? null
          : AppBar(title: const Text('Progreso de alumna')),
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 480),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_student != null) ...[
                    Text(
                      _student!['display_name'],
                      style: theme.textTheme.titleLarge,
                    ),
                    const SizedBox(height: 12),
                    Text(
                      'Categoría actual: ${_student!['category_name'] ?? 'Sin categoría registrada'}',
                    ),
                    Text(
                      'Grupo actual: ${_student!['group_name'] ?? 'Sin grupo'}',
                    ),
                    const SizedBox(height: 16),
                    Wrap(
                      spacing: 12,
                      runSpacing: 8,
                      children: [
                        OutlinedButton.icon(
                          key: const ValueKey('progress-evaluations'),
                          onPressed: _busy
                              ? null
                              : () => _open(
                                  EvaluationsPage(
                                    accessToken: widget.accessToken,
                                    studentId: widget.studentId,
                                    clientFactory: widget.clientFactory,
                                  ),
                                ),
                          icon: const Icon(Icons.assessment_outlined),
                          label: const Text('Evaluaciones'),
                        ),
                        OutlinedButton.icon(
                          key: const ValueKey('progress-categories'),
                          onPressed: _busy
                              ? null
                              : () => _open(
                                  CategoryProgressPage(
                                    accessToken: widget.accessToken,
                                    studentId: widget.studentId,
                                    clientFactory: widget.clientFactory,
                                  ),
                                ),
                          icon: const Icon(Icons.trending_up),
                          label: const Text('Historial de categoría'),
                        ),
                        OutlinedButton.icon(
                          key: const ValueKey('progress-absence-notices'),
                          onPressed: _busy
                              ? null
                              : () => _open(
                                  AbsenceNoticesPage(
                                    accessToken: widget.accessToken,
                                    initialStudentId: widget.studentId,
                                    clientFactory: widget.clientFactory,
                                  ),
                                ),
                          icon: const Icon(Icons.event_note_outlined),
                          label: const Text('Avisos de ausencia'),
                        ),
                      ],
                    ),
                    const SizedBox(height: 20),
                  ],
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          'Asistencia por período',
                          style: theme.textTheme.titleMedium,
                        ),
                      ),
                      PopupMenuButton<String>(
                        tooltip: 'Elegir período',
                        enabled: !_busy && _today != null,
                        onSelected: _selectPeriod,
                        itemBuilder: (_) => const [
                          PopupMenuItem(
                            value: 'recent',
                            child: Text('Últimos 30 días'),
                          ),
                          PopupMenuItem(
                            value: 'month',
                            child: Text('Este mes'),
                          ),
                          PopupMenuItem(
                            value: 'custom',
                            child: Text('Elegir fechas'),
                          ),
                        ],
                        icon: const Icon(Icons.date_range_outlined),
                      ),
                    ],
                  ),
                  if (_from != null && _to != null)
                    Text('${_date(_from!)} – ${_date(_to!)}'),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton.icon(
                      onPressed: _busy ? null : () => _load(_page),
                      icon: const Icon(Icons.refresh),
                      label: const Text('Actualizar'),
                    ),
                  ),
                  if (_busy) const LinearProgressIndicator(),
                  if (_error != null)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 16),
                      child: Text(
                        _error!,
                        style: TextStyle(color: theme.colorScheme.error),
                      ),
                    ),
                  if (_loaded && summary != null) ...[
                    Card.outlined(
                      margin: const EdgeInsets.only(bottom: 16),
                      child: Padding(
                        padding: const EdgeInsets.all(18),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(
                              'Resumen de asistencia',
                              style: theme.textTheme.titleMedium,
                            ),
                            const SizedBox(height: 12),
                            if (summary['percentage'] == null)
                              const Text(
                                'Sin porcentaje: no hay marcas confirmadas en este período.',
                              )
                            else
                              Text(
                                '${summary['numerator']} de ${summary['denominator']} clases confirmadas (${(summary['percentage'] as String).replaceAll('.', ',')} %).',
                              ),
                            const SizedBox(height: 12),
                            Text(summary['formula']),
                            const SizedBox(height: 12),
                            Wrap(
                              spacing: 16,
                              runSpacing: 8,
                              children: [
                                Text('Presentes: ${summary['present']}'),
                                Text('Ausentes: ${summary['absent']}'),
                                Text('Sin confirmar: ${summary['pending']}'),
                                Text('Canceladas: ${summary['cancelled']}'),
                                Text('Programadas: ${summary['future']}'),
                                Text(
                                  'Requieren revisión: ${summary['review']}',
                                ),
                              ],
                            ),
                            const SizedBox(height: 12),
                            Text(summary['exclusions']),
                            const SizedBox(height: 8),
                            Text(summary['scope_name']),
                            if ((summary['review'] as int) > 0) ...[
                              const SizedBox(height: 12),
                              Text(
                                'Hay registros que requieren revisión con Administración.',
                                style: TextStyle(
                                  color: theme.colorScheme.error,
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                    Text('Última consulta: $_consulted'),
                    const SizedBox(height: 16),
                    if (_rows.isEmpty)
                      const Text(
                        'No hay clases elegibles en el período seleccionado.',
                      ),
                  ],
                  for (final row in _rows)
                    Card.outlined(
                      margin: const EdgeInsets.only(bottom: 16),
                      child: Padding(
                        padding: const EdgeInsets.all(18),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(
                              row['group_name'],
                              style: theme.textTheme.titleMedium,
                            ),
                            const SizedBox(height: 10),
                            Text('Inicio: ${row['starts_at_display']}'),
                            Text('Término: ${row['ends_at_display']}'),
                            const SizedBox(height: 12),
                            Text(
                              row['status_name'],
                              style: theme.textTheme.titleMedium,
                            ),
                            if (row['has_absence_notice'] == true)
                              const Padding(
                                padding: EdgeInsets.only(top: 8),
                                child: Text(
                                  'Hay aviso de ausencia. No cambia la marca docente.',
                                ),
                              ),
                            if (!row['included_in_percentage'])
                              const Padding(
                                padding: EdgeInsets.only(top: 8),
                                child: Text('Fuera del porcentaje.'),
                              ),
                            const SizedBox(height: 12),
                            OutlinedButton.icon(
                              key: ValueKey('progress-session-${row['id']}'),
                              onPressed: _busy
                                  ? null
                                  : () => _open(
                                      AttendancePage(
                                        accessToken: widget.accessToken,
                                        sessionId: row['id'],
                                        clientFactory: widget.clientFactory,
                                      ),
                                    ),
                              icon: const Icon(Icons.fact_check_outlined),
                              label: const Text('Ver clase e historial'),
                            ),
                          ],
                        ),
                      ),
                    ),
                  if (_loaded && (_page > 1 || _next))
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        IconButton(
                          tooltip: 'Página anterior',
                          onPressed: _busy || _page == 1
                              ? null
                              : () => _load(_page - 1),
                          icon: const Icon(Icons.chevron_left),
                        ),
                        Text('Página $_page'),
                        IconButton(
                          tooltip: 'Página siguiente',
                          onPressed: _busy || !_next
                              ? null
                              : () => _load(_page + 1),
                          icon: const Icon(Icons.chevron_right),
                        ),
                      ],
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
