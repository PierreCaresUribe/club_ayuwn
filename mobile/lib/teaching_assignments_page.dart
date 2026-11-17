import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

typedef _Choice = ({int id, String name});

class _Assignment {
  const _Assignment({
    required this.id,
    required this.teacher,
    required this.start,
    required this.end,
    required this.substitution,
    required this.revokedAt,
  });

  factory _Assignment.fromJson(dynamic json) {
    if (json
        case {
          'id': final int id,
          'teacher_name': final String teacher,
          'starts_at': final String start,
          'ends_at': final Object? end,
          'is_substitution': final bool substitution,
          'revoked_at': final Object? revoked,
        }
        when (end == null || end is String) &&
            (revoked == null || revoked is String)) {
      return _Assignment(
        id: id,
        teacher: teacher,
        start: DateTime.parse(start).toLocal(),
        end: end == null ? null : DateTime.parse(end as String).toLocal(),
        substitution: substitution,
        revokedAt: revoked == null
            ? null
            : DateTime.parse(revoked as String).toLocal(),
      );
    }
    throw const FormatException();
  }

  final int id;
  final String teacher;
  final DateTime start;
  final DateTime? end;
  final bool substitution;
  final DateTime? revokedAt;

  bool get revoked => revokedAt != null;

  bool get finished => end != null && !DateTime.now().isBefore(end!);

  String get status {
    if (revoked) return 'Revocada';
    if (finished) return 'Finalizada';
    if (DateTime.now().isBefore(start)) return 'Programada';
    return 'Vigente';
  }
}

class _RequestFailed implements Exception {
  const _RequestFailed(this.status);
  final int status;
}

class TeachingAssignmentsPage extends StatefulWidget {
  const TeachingAssignmentsPage({super.key, required this.accessToken});
  final String accessToken;

  @override
  State<TeachingAssignmentsPage> createState() =>
      _TeachingAssignmentsPageState();
}

class _TeachingAssignmentsPageState extends State<TeachingAssignmentsPage> {
  final _client = http.Client();
  bool _busy = false;
  bool _loaded = false;
  String? _error;
  int? _group;
  int? _teacher;
  DateTime? _start;
  DateTime? _end;
  bool _substitution = false;
  List<_Choice> _groups = [];
  List<_Choice> _teachers = [];
  List<_Assignment> _assignments = [];

  @override
  void initState() {
    super.initState();
    _run(_load);
  }

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }

  Future<http.Response> _request(
    String method,
    String path, {
    Map<String, Object?>? body,
  }) async {
    final request = http.Request(method, Uri.parse('http://10.0.2.2:8000$path'))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json; charset=UTF-8';
      request.body = jsonEncode(body);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 10));
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw _RequestFailed(response.statusCode);
    }
    return response;
  }

  Future<void> _run(Future<void> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
    } on _RequestFailed catch (failure) {
      if (!mounted) return;
      if (failure.status == 401) {
        Navigator.of(context).pop(true);
        return;
      }
      setState(() {
        if (failure.status == 403) _loaded = false;
        _error = switch (failure.status) {
          403 => 'Tu cuenta no tiene permiso para gestionar asignaciones.',
          400 => 'Revisa la docente y las fechas de la asignación.',
          409 => 'La asignación ya fue revocada. Actualiza la información.',
          _ => 'No se pudo completar la solicitud.',
        };
      });
    } on TimeoutException {
      if (mounted)
        setState(() => _error = 'El servidor tardó demasiado en responder.');
    } on http.ClientException {
      if (mounted) setState(() => _error = 'No se pudo conectar al servidor.');
    } on FormatException {
      if (mounted)
        setState(() => _error = 'La respuesta del servidor es inválida.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  List<_Choice> _choices(List<dynamic> values) => [
    for (final value in values)
      switch (value) {
        {'id': final int id, 'name': final String name} => (id: id, name: name),
        _ => throw const FormatException(),
      },
  ];

  Future<void> _load() async {
    final query = _group == null ? '' : '?group_id=$_group';
    final response = await _request('GET', '/api/asignaciones-docentes/$query');
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body case {
      'groups': final List groups,
      'teachers': final List teachers,
      'assignments': final List assignments,
    }) {
      final groupChoices = _choices(groups);
      final teacherChoices = _choices(teachers);
      final assignmentList = assignments.map(_Assignment.fromJson).toList();
      if (!mounted) return;
      setState(() {
        _groups = groupChoices;
        _teachers = teacherChoices;
        _assignments = assignmentList;
        if (!_teachers.any((teacher) => teacher.id == _teacher))
          _teacher = null;
        _loaded = true;
      });
      return;
    }
    throw const FormatException();
  }

  String _formatDate(DateTime date) =>
      '${date.day.toString().padLeft(2, '0')}/${date.month.toString().padLeft(2, '0')}/'
      '${date.year} ${date.hour.toString().padLeft(2, '0')}:${date.minute.toString().padLeft(2, '0')}';

  Future<void> _pickDate({required bool end}) async {
    final initial = (end ? _end : _start) ?? DateTime.now();
    final date = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(initial.year - 5),
      lastDate: DateTime(initial.year + 5),
      helpText: end ? 'Fecha de término' : 'Fecha de inicio',
      cancelText: 'Cancelar',
      confirmText: 'Continuar',
    );
    if (!mounted || date == null) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(initial),
      helpText: end ? 'Hora de término' : 'Hora de inicio',
      cancelText: 'Cancelar',
      confirmText: 'Aceptar',
    );
    if (!mounted || time == null) return;
    final chosen = DateTime(
      date.year,
      date.month,
      date.day,
      time.hour,
      time.minute,
    );
    setState(() {
      if (end) {
        _end = chosen;
      } else {
        _start = chosen;
      }
    });
  }

  Future<void> _create() async {
    final group = _group;
    final teacher = _teacher;
    final start = _start;
    final end = _end;
    if (group == null || teacher == null || start == null) {
      setState(() => _error = 'Selecciona un grupo, una docente y el inicio.');
      return;
    }
    if (_substitution && end == null) {
      setState(() => _error = 'Indica cuándo termina la sustitución.');
      return;
    }
    if (end != null && !end.isAfter(start)) {
      setState(() => _error = 'El término debe ser posterior al inicio.');
      return;
    }
    await _run(() async {
      await _request(
        'POST',
        '/api/asignaciones-docentes/',
        body: {
          'teacher_id': teacher,
          'group_id': group,
          'starts_at': start.toUtc().toIso8601String(),
          'ends_at': end?.toUtc().toIso8601String(),
          'is_substitution': _substitution,
        },
      );
      if (!mounted) return;
      setState(() => _loaded = false);
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Asignación registrada.')));
      await _load();
    });
  }

  Future<void> _revoke(_Assignment assignment) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('¿Revocar esta asignación?'),
        content: Text(
          '${assignment.teacher} perderá el acceso que le otorga esta asignación.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Revocar'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
    await _run(() async {
      await _request(
        'POST',
        '/api/asignaciones-docentes/${assignment.id}/revocar/',
      );
      if (!mounted) return;
      setState(() => _loaded = false);
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Asignación revocada.')));
      await _load();
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: AppBar(title: const Text('Asignaciones docentes')),
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_busy)
                    const LinearProgressIndicator(
                      semanticsLabel: 'Procesando solicitud',
                    ),
                  if (_error case final message?)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 16),
                      child: Semantics(
                        liveRegion: true,
                        child: Text(
                          message,
                          style: TextStyle(color: theme.colorScheme.error),
                        ),
                      ),
                    ),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton.icon(
                      onPressed: _busy ? null : () => _run(_load),
                      icon: const Icon(Icons.refresh),
                      label: const Text('Actualizar'),
                    ),
                  ),
                  if (_loaded) ...[
                    if (_groups.isEmpty)
                      const Text('No hay grupos registrados.')
                    else
                      DropdownButtonFormField<int>(
                        initialValue: _group,
                        isExpanded: true,
                        decoration: const InputDecoration(labelText: 'Grupo'),
                        items: [
                          for (final group in _groups)
                            DropdownMenuItem(
                              value: group.id,
                              child: Text(group.name),
                            ),
                        ],
                        onChanged: _busy
                            ? null
                            : (id) {
                                setState(() {
                                  _group = id;
                                  _loaded = false;
                                  _teacher = null;
                                  _start = null;
                                  _end = null;
                                  _substitution = false;
                                });
                                _run(_load);
                              },
                      ),
                    if (_group != null) ...[
                      const SizedBox(height: 16),
                      Card.outlined(
                        margin: EdgeInsets.zero,
                        child: Padding(
                          padding: const EdgeInsets.all(20),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Text(
                                'Nueva asignación',
                                style: theme.textTheme.titleLarge,
                              ),
                              const SizedBox(height: 16),
                              if (_teachers.isEmpty)
                                const Text(
                                  'No hay cuentas docentes activas para asignar.',
                                )
                              else ...[
                                DropdownButtonFormField<int>(
                                  key: ValueKey(_group),
                                  initialValue: _teacher,
                                  isExpanded: true,
                                  decoration: const InputDecoration(
                                    labelText: 'Docente',
                                  ),
                                  items: [
                                    for (final teacher in _teachers)
                                      DropdownMenuItem(
                                        value: teacher.id,
                                        child: Text(teacher.name),
                                      ),
                                  ],
                                  onChanged: _busy
                                      ? null
                                      : (id) => setState(() => _teacher = id),
                                ),
                                const SizedBox(height: 12),
                                OutlinedButton.icon(
                                  onPressed: _busy
                                      ? null
                                      : () => _pickDate(end: false),
                                  icon: const Icon(Icons.event_outlined),
                                  label: Text(
                                    _start == null
                                        ? 'Elegir inicio'
                                        : 'Inicio: ${_formatDate(_start!)}',
                                  ),
                                ),
                                SwitchListTile(
                                  contentPadding: EdgeInsets.zero,
                                  title: const Text('Sustitución temporal'),
                                  value: _substitution,
                                  onChanged: _busy
                                      ? null
                                      : (value) => setState(
                                          () => _substitution = value,
                                        ),
                                ),
                                OutlinedButton.icon(
                                  onPressed: _busy
                                      ? null
                                      : () => _pickDate(end: true),
                                  icon: const Icon(Icons.event_outlined),
                                  label: Text(
                                    _end == null
                                        ? 'Elegir término'
                                        : 'Término: ${_formatDate(_end!)}',
                                  ),
                                ),
                                if (_end != null && !_substitution)
                                  TextButton(
                                    onPressed: _busy
                                        ? null
                                        : () => setState(() => _end = null),
                                    child: const Text('Sin fecha de término'),
                                  ),
                                const SizedBox(height: 16),
                                FilledButton(
                                  onPressed: _busy ? null : _create,
                                  child: const Text('Guardar asignación'),
                                ),
                              ],
                            ],
                          ),
                        ),
                      ),
                      const SizedBox(height: 24),
                      Text(
                        'Asignaciones del grupo',
                        style: theme.textTheme.titleLarge,
                      ),
                      const SizedBox(height: 12),
                      if (_assignments.isEmpty)
                        const Text('Este grupo todavía no tiene asignaciones.'),
                      for (final assignment in _assignments)
                        Card.outlined(
                          child: Padding(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                Text(
                                  assignment.teacher,
                                  style: theme.textTheme.titleMedium,
                                ),
                                const SizedBox(height: 8),
                                Text(
                                  '${assignment.status}${assignment.substitution ? ' · Sustitución' : ''}',
                                ),
                                Text(
                                  'Inicio: ${_formatDate(assignment.start)}',
                                ),
                                if (assignment.revokedAt case final revokedAt?)
                                  Text(
                                    'Revocada el: ${_formatDate(revokedAt)}',
                                  ),
                                Text(
                                  assignment.end == null
                                      ? 'Sin término programado'
                                      : 'Término programado: ${_formatDate(assignment.end!)}',
                                ),
                                if (!assignment.revoked && !assignment.finished)
                                  TextButton(
                                    onPressed: _busy
                                        ? null
                                        : () => _revoke(assignment),
                                    style: TextButton.styleFrom(
                                      foregroundColor: theme.colorScheme.error,
                                    ),
                                    child: const Text('Revocar asignación'),
                                  ),
                              ],
                            ),
                          ),
                        ),
                    ],
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
