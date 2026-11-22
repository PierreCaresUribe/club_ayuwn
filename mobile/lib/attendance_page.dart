import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';

typedef _Call = Future<Map<String, dynamic>> Function(
  String,
  String, [
  Map<String, Object>?,
]);

class _Failure implements Exception {
  const _Failure(this.status, this.message);
  final int status;
  final String message;
}

String _label(dynamic status) => switch (status) {
  'present' => 'Presente',
  'absent' => 'Ausente',
  _ => 'Sin registro confirmado',
};
String _error(Object error) => switch (error) {
  _Failure(:final message) => message,
  TimeoutException() =>
    'No pudimos confirmar el resultado. Puedes reintentar el mismo envío.',
  http.ClientException() =>
    'No se pudo conectar al club. Puedes reintentar el mismo envío.',
  _ => 'La respuesta del servidor es inválida. Actualiza antes de continuar.',
};

class AttendancePage extends StatefulWidget {
  const AttendancePage({
    super.key,
    required this.accessToken,
    required this.sessionId,
    this.clientFactory,
  });
  final String accessToken;
  final String sessionId;
  final http.Client Function()? clientFactory;
  @override
  State<AttendancePage> createState() => _AttendancePageState();
}

class _AttendancePageState extends State<AttendancePage> {
  late final http.Client _client;
  List<Map<String, dynamic>> _records = [];
  final Map<int, String?> _marks = {};
  Map<String, dynamic>? _session;
  Map<String, Object>? _pending;
  String? _token, _message, _serverMessage, _deadline;
  bool _busy = false,
      _loaded = false,
      _canConfirm = false,
      _confirmed = false,
      _stale = false;
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _client.close();
    super.dispose();
  }

  Future<Map<String, dynamic>> _call(
    String method,
    String path, [
    Map<String, Object>? body,
  ]) async {
    final request = http.Request(method, apiUri(path))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json; charset=UTF-8';
      request.body = jsonEncode(body);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 30));
    if (response.statusCode != 200) {
      var message = switch (response.statusCode) {
        401 => 'La sesión venció.',
        403 => 'No tienes permiso para esta asistencia.',
        409 => 'La asistencia cambió. Actualiza antes de continuar.',
        400 => 'Revisa las marcas y el motivo.',
        _ => 'No se pudo completar la operación.',
      };
      if (response.statusCode == 400 || response.statusCode == 409) {
        final data = jsonDecode(utf8.decode(response.bodyBytes));
        if (data is Map) {
          if (data['detail'] is String) {
            message = data['detail'];
          } else {
            for (final value in data.values) {
              if (value is List && value.isNotEmpty && value.first is String) {
                message = value.first;
                break;
              }
            }
          }
        }
      }
      throw _Failure(response.statusCode, message);
    }
    final data = jsonDecode(utf8.decode(response.bodyBytes));
    if (data is! Map<String, dynamic>) throw const FormatException();
    return data;
  }

  Future<void> _load() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _records = [];
      _marks.clear();
      _session = null;
      _serverMessage = null;
      _deadline = null;
      _canConfirm = false;
      _message = null;
    });
    try {
      final data = await _call(
        'GET',
        '/api/entrenamientos/${widget.sessionId}/asistencia/',
      );
      if (!mounted) return;
      if (data['session'] is! Map<String, dynamic> ||
          data['session']['id'] != widget.sessionId ||
          data['session']['revision'] is! int ||
          data['session']['group_name'] is! String ||
          data['session']['starts_at_display'] is! String ||
          data['records'] is! List ||
          data['can_confirm'] is! bool ||
          data['confirmed'] is! bool ||
          data['message'] is! String)
        throw const FormatException();
      final records = <Map<String, dynamic>>[];
      for (final row in data['records']) {
        if (row is! Map<String, dynamic> ||
            row['student_id'] is! int ||
            row['display_name'] is! String ||
            ![null, 'present', 'absent'].contains(row['status']) ||
            row['can_correct'] is! bool ||
            (row['id'] != null && row['id'] is! String) ||
            (row['revision'] != null && row['revision'] is! int))
          throw const FormatException();
        final notices = row['absence_notices'] ?? [];
        if (notices is! List ||
            (row['absence_notice_count'] != null &&
                row['absence_notice_count'] is! int) ||
            (row['absence_notice_message'] != null &&
                row['absence_notice_message'] is! String))
          throw const FormatException();
        for (final notice in notices) {
          if (notice is! Map ||
              notice['periods'] is! List ||
              [
                'id',
                'author_name',
                'reported_at_display',
                'timing_name',
              ].any((key) => notice[key] is! String))
            throw const FormatException();
          for (final period in notice['periods']) {
            if (period is! Map ||
                period['from_date_display'] is! String ||
                period['to_date_display'] is! String)
              throw const FormatException();
          }
        }
        records.add({
          ...row,
          'absence_notices': notices,
          'absence_notice_count': row['absence_notice_count'] ?? notices.length,
        });
      }
      if (data['can_confirm'] == true &&
          (data['roster_token'] is! String || records.isEmpty))
        throw const FormatException();
      setState(() {
        _session = data['session'];
        _records = records;
        _confirmed = data['confirmed'];
        _canConfirm = data['can_confirm'];
        _serverMessage = data['message'];
        _token = data['roster_token'] as String?;
        _deadline = data['entry_deadline_display'] as String?;
        _marks.addEntries(
          records.map(
            (row) =>
                MapEntry(row['student_id'] as int, row['status'] as String?),
          ),
        );
        _pending = null;
        _stale = false;
        _loaded = true;
      });
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, true);
        return;
      }
      setState(() => _message = _error(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _confirm() async {
    if (_busy || _stale || !_canConfirm) return;
    if (_pending == null) {
      if (_records.any((row) => _marks[row['student_id']] == null)) {
        setState(
          () => _message = 'Marca presente o ausente para todas las alumnas antes de confirmar.',
        );
        return;
      }
      _pending = Map.unmodifiable({
        'request_id': newRequestId(),
        'revision': _session!['revision'] as int,
        'roster_token': _token!,
        'records': _records
            .map(
              (row) => {
                'student_id': row['student_id'],
                'status': _marks[row['student_id']]!,
              },
            )
            .toList(),
      });
    }
    setState(() {
      _busy = true;
      _message = null;
    });
    var saved = false;
    try {
      final result = await _call(
        'POST',
        '/api/entrenamientos/${widget.sessionId}/asistencia/',
        _pending,
      );
      if (!mounted) return;
      if (result['confirmed'] != true) throw const FormatException();
      saved = true;
      _pending = null;
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, true);
        return;
      }
      setState(() {
        _message = _error(error);
        if (error is _Failure && error.status < 500) {
          _pending = null;
          _stale = error.status == 409 || error.status == 403;
        }
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    if (saved && mounted) await _load();
  }

  Future<void> _correct(Map<String, dynamic> row) async {
    final result = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _CorrectionDialog(row: row, call: _call),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.pop(context, true);
      return;
    }
    if (result != null) await _load();
  }

  Future<void> _history(Map<String, dynamic> row) async {
    final result = await showDialog<String>(
      context: context,
      builder: (_) => _HistoryDialog(row: row, call: _call),
    );
    if (mounted && result == 'expired') Navigator.pop(context, true);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Asistencia')),
    body: SafeArea(
      child: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: ListView(
            padding: const EdgeInsets.all(20),
            children: [
              if (_session != null) ...[
                Text(
                  _session!['group_name'],
                  style: Theme.of(context).textTheme.titleLarge,
                ),
                const SizedBox(height: 8),
                Text('Inicio: ${_session!['starts_at_display']}'),
              ],
              Align(
                alignment: Alignment.centerRight,
                child: TextButton.icon(
                  onPressed: _busy ? null : _load,
                  icon: const Icon(Icons.refresh),
                  label: const Text('Actualizar'),
                ),
              ),
              if (_busy) const LinearProgressIndicator(),
              if (_message != null)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  child: Text(
                    _message!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
              if (_loaded) ...[
                Text(_serverMessage ?? ''),
                if (!_confirmed &&
                    _deadline != null &&
                    _session?['status'] != 'cancelled')
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text('Límite de registro: $_deadline'),
                  ),
                const SizedBox(height: 16),
                if (_records.isEmpty)
                  const Text('No hay registros de asistencia visibles.'),
                for (final row in _records)
                  Card.outlined(
                    margin: const EdgeInsets.only(bottom: 16),
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            row['display_name'],
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          if (_canConfirm)
                            SegmentedButton<String>(
                              key: ValueKey(
                                'attendance-mark-${row['student_id']}',
                              ),
                              emptySelectionAllowed: true,
                              segments: const [
                                ButtonSegment(
                                  value: 'present',
                                  label: Text('Presente'),
                                ),
                                ButtonSegment(
                                  value: 'absent',
                                  label: Text('Ausente'),
                                ),
                              ],
                              selected: {
                                if (_marks[row['student_id']] != null)
                                  _marks[row['student_id']]!,
                              },
                              onSelectionChanged:
                                  _busy || _pending != null || _stale
                                  ? null
                                  : (values) => setState(
                                      () => _marks[row['student_id']] =
                                          values.isEmpty ? null : values.single,
                                    ),
                            )
                          else
                            Text(
                              _label(row['status']),
                              style: TextStyle(
                                fontWeight: FontWeight.bold,
                                color: row['status'] == 'absent'
                                    ? Theme.of(context).colorScheme.error
                                    : null,
                              ),
                            ),
                          if ((row['absence_notices'] as List).isNotEmpty) ...[
                            const SizedBox(height: 16),
                            Container(
                              padding: const EdgeInsets.all(14),
                              decoration: BoxDecoration(
                                color: Theme.of(context)
                                    .colorScheme
                                    .secondaryContainer,
                                borderRadius: BorderRadius.circular(12),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  Text(
                                    'Avisos de ausencia: ${row['absence_notice_count']}',
                                    style: const TextStyle(
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                  if (row['absence_notice_message'] !=
                                      null) ...[
                                    const SizedBox(height: 8),
                                    Text(row['absence_notice_message']),
                                  ],
                                  for (final notice
                                      in row['absence_notices']) ...[
                                    const SizedBox(height: 12),
                                    for (final period in notice['periods'])
                                      Text(
                                        '${period['from_date_display']} – ${period['to_date_display']}',
                                      ),
                                    Text(
                                      '${notice['timing_name']} · ${notice['author_name']}',
                                    ),
                                    Text(
                                      'Avisado: ${notice['reported_at_display']}',
                                    ),
                                  ],
                                  if ((row['absence_notice_count'] as int) >
                                      (row['absence_notices'] as List).length)
                                    const Padding(
                                      padding: EdgeInsets.only(top: 8),
                                      child: Text(
                                        'Se muestran los tres avisos más recientes.',
                                      ),
                                    ),
                                ],
                              ),
                            ),
                          ],
                          if (row['id'] != null) ...[
                            const SizedBox(height: 8),
                            Text('Registro inicial: ${row['author_name']}'),
                            Text(
                              'Última actualización: ${row['updated_by_name']} · ${row['updated_at_display']}',
                            ),
                            const SizedBox(height: 12),
                            Wrap(
                              spacing: 12,
                              children: [
                                TextButton.icon(
                                  key: ValueKey(
                                    'attendance-history-${row['id']}',
                                  ),
                                  onPressed: _busy ? null : () => _history(row),
                                  icon: const Icon(Icons.history),
                                  label: const Text('Historial'),
                                ),
                                if (row['can_correct'] == true)
                                  OutlinedButton.icon(
                                    key: ValueKey(
                                      'attendance-correct-${row['id']}',
                                    ),
                                    onPressed: _busy
                                        ? null
                                        : () => _correct(row),
                                    icon: const Icon(Icons.edit_outlined),
                                    label: const Text('Corregir'),
                                  ),
                              ],
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                if (_canConfirm) ...[
                  const SizedBox(height: 8),
                  Text(
                    'Sin marcar: ${_records.where((row) => _marks[row['student_id']] == null).length}',
                  ),
                  const SizedBox(height: 12),
                  FilledButton(
                    key: const ValueKey('attendance-confirm'),
                    onPressed: _busy || _stale ? null : _confirm,
                    child: Text(
                      _pending != null
                          ? 'Reintentar confirmación'
                          : 'Confirmar asistencia',
                    ),
                  ),
                ],
              ],
            ],
          ),
        ),
      ),
    ),
  );
}

class _CorrectionDialog extends StatefulWidget {
  const _CorrectionDialog({required this.row, required this.call});
  final Map<String, dynamic> row;
  final _Call call;
  @override
  State<_CorrectionDialog> createState() => _CorrectionDialogState();
}

class _CorrectionDialogState extends State<_CorrectionDialog> {
  final _form = GlobalKey<FormState>();
  final _reason = TextEditingController();
  late String _status;
  bool _busy = false, _stale = false;
  Map<String, Object>? _pending;
  String? _message;
  @override
  void initState() {
    super.initState();
    _status = widget.row['status'];
  }

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || _stale) return;
    if (_pending == null) {
      if (!_form.currentState!.validate()) return;
      if (_status == widget.row['status']) {
        setState(
          () => _message = 'Selecciona un estado diferente al registrado.',
        );
        return;
      }
      _pending = Map.unmodifiable({
        'request_id': newRequestId(),
        'revision': widget.row['revision'] as int,
        'status': _status,
        'reason': _reason.text.trim(),
      });
    }
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final result = await widget.call(
        'POST',
        '/api/asistencias/${widget.row['id']}/corregir/',
        _pending,
      );
      if (!mounted) return;
      if (result['id'] != widget.row['id'] ||
          !['present', 'absent'].contains(result['status']))
        throw const FormatException();
      Navigator.pop(context, 'saved');
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, 'expired');
        return;
      }
      setState(() {
        _message = _error(error);
        if (error is _Failure && error.status < 500) {
          _pending = null;
          _stale = error.status == 409 || error.status == 403;
        }
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Corregir asistencia'),
    scrollable: true,
    content: SizedBox(
      width: 420,
      child: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(widget.row['display_name']),
            const SizedBox(height: 12),
            Text('Valor registrado: ${_label(widget.row['status'])}'),
            const SizedBox(height: 16),
            SegmentedButton<String>(
              key: const ValueKey('attendance-correction-status'),
              segments: const [
                ButtonSegment(value: 'present', label: Text('Presente')),
                ButtonSegment(value: 'absent', label: Text('Ausente')),
              ],
              selected: {_status},
              onSelectionChanged: _busy || _pending != null || _stale
                  ? null
                  : (values) => setState(() => _status = values.single),
            ),
            const SizedBox(height: 16),
            TextFormField(
              key: const ValueKey('attendance-correction-reason'),
              controller: _reason,
              enabled: !_busy && _pending == null && !_stale,
              minLines: 2,
              maxLines: 4,
              maxLength: 300,
              decoration: const InputDecoration(
                labelText: 'Motivo de corrección',
                helperText: 'Evita datos personales o de salud.',
              ),
              validator: (value) => value == null || value.trim().isEmpty
                  ? 'Indica el motivo de la corrección.'
                  : null,
            ),
            if (_message != null)
              Text(
                _message!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (_busy) const LinearProgressIndicator(),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: _busy ? null : () => Navigator.pop(context),
        child: const Text('Volver'),
      ),
      if (_stale)
        FilledButton(
          onPressed: () => Navigator.pop(context, 'reload'),
          child: const Text('Actualizar lista'),
        )
      else
        FilledButton(
          key: const ValueKey('attendance-correction-confirm'),
          onPressed: _busy ? null : _submit,
          child: Text(
            _pending != null ? 'Reintentar corrección' : 'Guardar corrección',
          ),
        ),
    ],
  );
}

class _HistoryDialog extends StatefulWidget {
  const _HistoryDialog({required this.row, required this.call});
  final Map<String, dynamic> row;
  final _Call call;
  @override
  State<_HistoryDialog> createState() => _HistoryDialogState();
}

class _HistoryDialogState extends State<_HistoryDialog> {
  List<Map<String, dynamic>> _rows = [];
  bool _busy = false, _loaded = false, _next = false;
  int _page = 1;
  String? _message;
  @override
  void initState() {
    super.initState();
    _load(1);
  }

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _message = null;
    });
    try {
      final result = await widget.call(
        'GET',
        '/api/asistencias/${widget.row['id']}/historial/?page=$page',
      );
      if (!mounted) return;
      if (result['results'] is! List || result['count'] is! int)
        throw const FormatException();
      final rows = <Map<String, dynamic>>[];
      for (final row in result['results']) {
        if (row is! Map<String, dynamic> ||
            ![null, 'present', 'absent'].contains(row['before_status']) ||
            !['present', 'absent'].contains(row['after_status']) ||
            row['actor_name'] is! String ||
            row['created_at_display'] is! String ||
            row['effective_at_display'] is! String ||
            (row['reason'] != null && row['reason'] is! String))
          throw const FormatException();
        rows.add(row);
      }
      setState(() {
        _rows = rows;
        _next = result['next'] != null;
        _page = page;
        _loaded = true;
      });
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, 'expired');
        return;
      }
      setState(() => _message = _error(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Historial de esta asistencia'),
    content: SizedBox(
      width: 440,
      height: MediaQuery.sizeOf(context).height * 0.55,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(widget.row['display_name']),
          const SizedBox(height: 12),
          if (_busy) const LinearProgressIndicator(),
          if (_message != null)
            Text(
              _message!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          Expanded(
            child: ListView(
              children: [
                if (_loaded && _rows.isEmpty)
                  const Text('No hay cambios registrados.'),
                for (final row in _rows)
                  Card.outlined(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            row['before_status'] == null
                                ? 'Registro inicial: ${_label(row['after_status'])}'
                                : '${_label(row['before_status'])} → ${_label(row['after_status'])}',
                          ),
                          const SizedBox(height: 8),
                          Text(
                            '${row['actor_name']} · ${row['created_at_display']}',
                          ),
                          if (row['effective_at_display'] !=
                              row['created_at_display'])
                            Text('Efectivo: ${row['effective_at_display']}'),
                          if (row['reason'] != null) ...[
                            const SizedBox(height: 8),
                            Text('Motivo: ${row['reason']}'),
                          ],
                        ],
                      ),
                    ),
                  ),
              ],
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
                  onPressed: _busy || !_next ? null : () => _load(_page + 1),
                  icon: const Icon(Icons.chevron_right),
                ),
              ],
            ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Volver'),
      ),
    ],
  );
}
