import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';
import 'attendance_page.dart';

typedef _Group = ({int id, String name});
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

String _day(DateTime date) =>
    '${date.year.toString().padLeft(4, '0')}-${date.month.toString().padLeft(2, '0')}-${date.day.toString().padLeft(2, '0')}';
String _clock(TimeOfDay value) =>
    '${value.hour.toString().padLeft(2, '0')}:${value.minute.toString().padLeft(2, '0')}';
String _error(Object error) => switch (error) {
  _Failure(:final message) => message,
  TimeoutException() =>
    'No pudimos confirmar el resultado. Puedes reintentar el mismo envío.',
  http.ClientException() =>
    'No se pudo conectar al club. Puedes reintentar el mismo envío.',
  _ => 'La respuesta del servidor no es válida. Consulta la lista antes de repetir la operación.',
};

class TrainingSessionsPage extends StatefulWidget {
  const TrainingSessionsPage({
    super.key,
    required this.accessToken,
    this.clientFactory,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  @override
  State<TrainingSessionsPage> createState() => _TrainingSessionsPageState();
}

class _TrainingSessionsPageState extends State<TrainingSessionsPage> {
  late final http.Client _client;
  List<Map<String, dynamic>> _rows = [];
  List<_Group> _groups = [];
  String? _date;
  DateTime? _serverDay;
  int? _group;
  int _page = 1;
  bool _next = false, _busy = false, _loaded = false, _canCreate = false;
  String? _message;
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
    if (response.statusCode != 200 && response.statusCode != 201) {
      var message = switch (response.statusCode) {
        401 => 'La sesión venció. Inicia sesión nuevamente.',
        403 =>
          'Tu cuenta no tiene permiso para esta operación. Actualiza la lista.',
        409 => 'El entrenamiento cambió o tiene asistencia confirmada. Actualiza la lista.',
        400 => 'Revisa los datos del entrenamiento.',
        _ => 'No se pudo completar la operación. Intenta nuevamente.',
      };
      if (response.statusCode == 400 || response.statusCode == 409) {
        final data = jsonDecode(utf8.decode(response.bodyBytes));
        if (data is Map) {
          final detail = data['detail'];
          if (detail is String) {
            message = detail;
          } else {
            for (final value in data.values) {
              if (value is List && value.isNotEmpty && value.first is String) {
                message = value.first as String;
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

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _canCreate = false;
      _message = null;
    });
    try {
      final query = Uri(
        queryParameters: {
          'page': '$page',
          if (_date != null) 'day': _date!,
          if (_group != null) 'group_id': '$_group',
        },
      ).query;
      final data = await _call('GET', '/api/entrenamientos/?$query');
      if (!mounted) return;
      if (data['results'] is! List ||
          data['groups'] is! List ||
          data['day'] is! String ||
          data['count'] is! int ||
          data['can_create'] is! bool)
        throw const FormatException();
      final rows = <Map<String, dynamic>>[];
      for (final row in data['results']) {
        if (row is! Map<String, dynamic> ||
            row['id'] is! String ||
            row['group_name'] is! String ||
            row['starts_at_display'] is! String ||
            row['ends_at_display'] is! String ||
            row['revision'] is! int ||
            row['can_cancel'] is! bool ||
            !['scheduled', 'cancelled'].contains(row['status']) ||
            row['created_by_name'] is! String ||
            row['cancellation_reason'] is! String ||
            row['attendance_confirmed'] is! bool)
          throw const FormatException();
        rows.add(row);
      }
      final groups = <_Group>[];
      for (final group in data['groups']) {
        if (group case {'id': final int id, 'name': final String name}) {
          groups.add((id: id, name: name));
        } else {
          throw const FormatException();
        }
      }
      final server = DateTime.tryParse(
        data['server_time_local'] as String? ?? '',
      );
      final date = DateTime.tryParse(data['day']);
      if (server == null || date == null) throw const FormatException();
      setState(() {
        _rows = rows;
        _groups = groups;
        _date = data['day'];
        _serverDay = server;
        _canCreate = data['can_create'];
        _next = data['next'] != null;
        _page = page;
        _loaded = true;
      });
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, true);
        return;
      }
      setState(() {
        _message = _error(error);
        if (error is _Failure && error.status == 403) _group = null;
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pickDay() async {
    final initial = DateTime.tryParse(_date ?? '') ?? _serverDay;
    if (initial == null) return;
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(1),
      lastDate: DateTime(9999),
    );
    if (picked != null && mounted) {
      setState(() => _date = _day(picked));
      await _load(1);
    }
  }

  Future<void> _action([Map<String, dynamic>? row]) async {
    final initial = DateTime.tryParse(_date ?? '') ?? _serverDay;
    if (initial == null || _busy) return;
    final result = await showDialog<Map<String, String>>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _SessionDialog(
        call: _call,
        groups: _groups,
        initialDay: initial,
        row: row,
      ),
    );
    if (!mounted || result == null) return;
    if (result['action'] == 'expired') {
      Navigator.pop(context, true);
      return;
    }
    if (result['day'] != null) _date = result['day'];
    await _load(1);
  }

  Future<void> _attendance(Map<String, dynamic> row) async {
    final expired = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) => AttendancePage(
          accessToken: widget.accessToken,
          sessionId: row['id'],
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted) return;
    if (expired == true) {
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Entrenamientos')),
    floatingActionButton: _loaded && _canCreate
        ? FloatingActionButton.extended(
            key: const ValueKey('create-training-session'),
            onPressed: _busy ? null : () => _action(),
            icon: const Icon(Icons.add),
            label: const Text('Nuevo entrenamiento'),
          )
        : null,
    body: SafeArea(
      child: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: ListView(
            padding: const EdgeInsets.fromLTRB(20, 16, 20, 100),
            children: [
              Wrap(
                spacing: 12,
                runSpacing: 8,
                children: [
                  OutlinedButton.icon(
                    key: const ValueKey('training-day'),
                    onPressed: _busy ? null : _pickDay,
                    icon: const Icon(Icons.calendar_month_outlined),
                    label: Text(_date ?? 'Fecha del club'),
                  ),
                  TextButton.icon(
                    onPressed: _busy ? null : () => _load(1),
                    icon: const Icon(Icons.refresh),
                    label: const Text('Actualizar'),
                  ),
                ],
              ),
              if (_loaded && _groups.isNotEmpty) ...[
                const SizedBox(height: 12),
                DropdownButtonFormField<int>(
                  key: ValueKey('training-filter-$_group-${_groups.length}'),
                  initialValue: _group,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Grupo'),
                  items: [
                    const DropdownMenuItem<int>(
                      value: null,
                      child: Text('Todos mis grupos'),
                    ),
                    for (final group in _groups)
                      DropdownMenuItem(
                        value: group.id,
                        child: Text(group.name),
                      ),
                  ],
                  onChanged: _busy
                      ? null
                      : (value) {
                          setState(() => _group = value);
                          _load(1);
                        },
                ),
              ],
              const SizedBox(height: 16),
              if (_busy) const LinearProgressIndicator(),
              if (_message != null)
                Text(
                  _message!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              if (_loaded && _rows.isEmpty)
                const Text('No hay entrenamientos para esta fecha.'),
              for (final row in _rows)
                Card.outlined(
                  margin: const EdgeInsets.only(bottom: 16),
                  child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          row['group_name'],
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        const SizedBox(height: 10),
                        Text('Inicio: ${row['starts_at_display']}'),
                        Text('Término: ${row['ends_at_display']}'),
                        const SizedBox(height: 8),
                        Text('Registrado por: ${row['created_by_name']}'),
                        const SizedBox(height: 12),
                        if (row['status'] == 'cancelled') ...[
                          Text(
                            'Cancelado',
                            style: TextStyle(
                              color: Theme.of(context).colorScheme.error,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          Text('Motivo: ${row['cancellation_reason']}'),
                          Text(
                            'Por ${row['cancelled_by_name']} · ${row['cancelled_at_display']}',
                          ),
                          const SizedBox(height: 8),
                          const Text(
                            'Se publicó un aviso urgente de cancelación.',
                          ),
                        ] else if (row['attendance_confirmed'] == true)
                          const Text('Asistencia confirmada')
                        else
                          const Text('Programado'),
                        const SizedBox(height: 12),
                        OutlinedButton.icon(
                          key: ValueKey('training-attendance-${row['id']}'),
                          onPressed: _busy ? null : () => _attendance(row),
                          icon: const Icon(Icons.fact_check_outlined),
                          label: const Text('Asistencia'),
                        ),
                        if (row['can_cancel'] == true) ...[
                          const SizedBox(height: 12),
                          OutlinedButton.icon(
                            key: ValueKey('cancel-training-${row['id']}'),
                            onPressed: _busy ? null : () => _action(row),
                            icon: const Icon(Icons.event_busy_outlined),
                            label: const Text('Cancelar entrenamiento'),
                            style: OutlinedButton.styleFrom(
                              foregroundColor: Theme.of(context)
                                  .colorScheme
                                  .error,
                            ),
                          ),
                        ],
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
  );
}

class _SessionDialog extends StatefulWidget {
  const _SessionDialog({
    required this.call,
    required this.groups,
    required this.initialDay,
    this.row,
  });
  final _Call call;
  final List<_Group> groups;
  final DateTime initialDay;
  final Map<String, dynamic>? row;
  @override
  State<_SessionDialog> createState() => _SessionDialogState();
}

class _SessionDialogState extends State<_SessionDialog> {
  final _form = GlobalKey<FormState>();
  final _reason = TextEditingController();
  late DateTime _date;
  int? _group;
  TimeOfDay? _start, _end;
  Map<String, Object>? _pending;
  bool _busy = false, _stale = false;
  String? _message;
  bool get _creating => widget.row == null;
  bool get _editable => !_busy && _pending == null && !_stale;
  @override
  void initState() {
    super.initState();
    _date = widget.initialDay;
    if (widget.groups.length == 1) _group = widget.groups.single.id;
  }

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final date = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: DateTime(1),
      lastDate: DateTime(9999),
    );
    if (mounted && date != null) setState(() => _date = date);
  }

  Future<void> _pickTime(bool start) async {
    final time = await showTimePicker(
      context: context,
      initialEntryMode: TimePickerEntryMode.input,
      initialTime:
          (start ? _start : _end) ?? const TimeOfDay(hour: 17, minute: 0),
    );
    if (mounted && time != null)
      setState(() {
        if (start)
          _start = time;
        else
          _end = time;
      });
  }

  Future<void> _submit() async {
    if (_busy || _stale) return;
    if (_pending == null) {
      if (!_form.currentState!.validate()) return;
      if (_creating && (_start == null || _end == null)) {
        setState(() => _message = 'Indica las horas de inicio y término.');
        return;
      }
      _pending = Map.unmodifiable({
        'request_id': newRequestId(),
        if (_creating) ...{
          'group_id': _group!,
          'starts_at': '${_day(_date)}T${_clock(_start!)}:00',
          'ends_at': '${_day(_date)}T${_clock(_end!)}:00',
        } else ...{
          'revision': widget.row!['revision'] as int,
          'reason': _reason.text.trim(),
        },
      });
    }
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final result = await widget.call(
        'POST',
        _creating
            ? '/api/entrenamientos/'
            : '/api/entrenamientos/${widget.row!['id']}/cancelar/',
        _pending,
      );
      if (!mounted) return;
      if (result['id'] is! String ||
          !['scheduled', 'cancelled'].contains(result['status']) ||
          (!_creating && result['status'] != 'cancelled'))
        throw const FormatException();
      Navigator.pop(context, {'action': 'saved', 'day': _day(_date)});
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, {'action': 'expired'});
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
    title: Text(_creating ? 'Nuevo entrenamiento' : 'Cancelar entrenamiento'),
    scrollable: true,
    content: SizedBox(
      width: 420,
      child: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_message != null) ...[
              Text(
                _message!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
              const SizedBox(height: 12),
            ],
            if (_creating) ...[
              DropdownButtonFormField<int>(
                key: const ValueKey('training-create-group'),
                initialValue: _group,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Grupo'),
                items: [
                  for (final group in widget.groups)
                    DropdownMenuItem(value: group.id, child: Text(group.name)),
                ],
                onChanged: _editable
                    ? (value) => setState(() => _group = value)
                    : null,
                validator: (value) =>
                    value == null ? 'Selecciona un grupo.' : null,
              ),
              const SizedBox(height: 16),
              OutlinedButton.icon(
                onPressed: _editable ? _pickDate : null,
                icon: const Icon(Icons.calendar_month_outlined),
                label: Text('Fecha: ${_day(_date)}'),
              ),
              const SizedBox(height: 12),
              OutlinedButton(
                key: const ValueKey('training-start-time'),
                onPressed: _editable ? () => _pickTime(true) : null,
                child: Text(
                  _start == null
                      ? 'Hora de inicio'
                      : 'Inicio: ${_clock(_start!)}',
                ),
              ),
              const SizedBox(height: 12),
              OutlinedButton(
                key: const ValueKey('training-end-time'),
                onPressed: _editable ? () => _pickTime(false) : null,
                child: Text(
                  _end == null
                      ? 'Hora de término'
                      : 'Término: ${_clock(_end!)}',
                ),
              ),
            ] else ...[
              Text(
                '${widget.row!['group_name']} · ${widget.row!['starts_at_display']}',
              ),
              const SizedBox(height: 16),
              TextFormField(
                key: const ValueKey('training-cancellation-reason'),
                controller: _reason,
                enabled: _editable,
                maxLength: 300,
                minLines: 2,
                maxLines: 4,
                decoration: const InputDecoration(
                  labelText: 'Motivo de cancelación',
                  helperText: 'Evita incluir datos personales o de salud.',
                ),
                validator: (value) => value == null || value.trim().isEmpty
                    ? 'Indica el motivo de cancelación.'
                    : null,
              ),
              const SizedBox(height: 12),
              const Text(
                'Se publicará un aviso urgente. La recuperación no se crea automáticamente.',
              ),
            ],
            if (_busy)
              const Padding(
                padding: EdgeInsets.only(top: 16),
                child: LinearProgressIndicator(),
              ),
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
          onPressed: () => Navigator.pop(context, {'action': 'reload'}),
          child: const Text('Actualizar lista'),
        )
      else
        FilledButton(
          key: const ValueKey('training-confirm-action'),
          onPressed: _busy ? null : _submit,
          style: !_creating
              ? FilledButton.styleFrom(
                  backgroundColor: Theme.of(context).colorScheme.error,
                  foregroundColor: Theme.of(context).colorScheme.onError,
                )
              : null,
          child: Text(
            _pending != null
                ? 'Reintentar envío'
                : (_creating ? 'Registrar' : 'Confirmar cancelación'),
          ),
        ),
    ],
  );
}
