import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';

typedef _Call = Future<Map<String, dynamic>> Function(
  String method,
  String path, [
  Map<String, Object>? data,
]);

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

String _message(Object error) {
  if (error is _Failure) {
    if (error.status == 403)
      return 'Tu cuenta no tiene permiso para esta evaluación.';
    if (error.status == 409)
      return 'Los datos cambiaron. Actualiza antes de continuar.';
    if (error.status == 400)
      return 'Revisa la nota, la fecha y los campos obligatorios.';
  }
  return 'No pudimos confirmar la operación. Comprueba la conexión y vuelve a intentar.';
}

String _grade(Object? value) => '$value'.replaceAll('.', ',');
String _date(String value) => value.split('-').reversed.join('/');
bool _validRow(Map<String, dynamic> row) =>
    row['id'] is String &&
    row['revision'] is int &&
    row['can_correct'] is bool &&
    [
      'criterion',
      'grade',
      'evaluation_date',
      'evaluation_date_display',
      'author_name',
      'group_name',
      'created_at_display',
      'updated_at_display',
    ].every((key) => row[key] is String);

class EvaluationsPage extends StatefulWidget {
  const EvaluationsPage({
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
  State<EvaluationsPage> createState() => _EvaluationsPageState();
}

class _EvaluationsPageState extends State<EvaluationsPage> {
  late final http.Client _client;
  List<Map<String, dynamic>> _rows = [];
  String? _name, _today, _error;
  int _revision = 0, _page = 1;
  bool _busy = false, _loaded = false, _next = false, _canCreate = false;
  Map<String, Object>? _pendingCreate;
  final Map<String, Map<String, Object>> _pendingCorrections = {};
  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load(1);
  }

  @override
  void dispose() {
    _client.close();
    _pendingCorrections.clear();
    _pendingCreate = null;
    super.dispose();
  }

  Future<Map<String, dynamic>> _call(
    String method,
    String path, [
    Map<String, Object>? data,
  ]) async {
    final request = http.Request(method, apiUri(path))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (data != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(data);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 20));
    if (response.statusCode != 200 && response.statusCode != 201)
      throw _Failure(response.statusCode);
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body is! Map<String, dynamic>) throw const FormatException();
    return body;
  }

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _name = null;
      _canCreate = false;
      _error = null;
    });
    try {
      final body = await _call(
        'GET',
        '/api/alumnas/${widget.studentId}/evaluaciones/?page=$page',
      );
      if (!mounted) return;
      if (body['student'] is! Map ||
          body['student']['id'] != widget.studentId ||
          body['student']['display_name'] is! String ||
          body['student']['revision'] is! int ||
          body['results'] is! List ||
          body['can_create'] is! bool ||
          body['today'] is! String ||
          body['count'] is! int ||
          (body['next'] != null && body['next'] is! String))
        throw const FormatException();
      final rows = <Map<String, dynamic>>[];
      for (final row in body['results']) {
        if (row is! Map<String, dynamic> ||
            !_validRow(row) ||
            row['student_id'] != widget.studentId)
          throw const FormatException();
        rows.add(row);
      }
      setState(() {
        _rows = rows;
        _name = body['student']['display_name'];
        _revision = body['student']['revision'];
        _today = body['today'];
        _canCreate = body['can_create'];
        _page = page;
        _next = body['next'] != null;
        _loaded = true;
      });
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, true);
        return;
      }
      setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _edit([Map<String, dynamic>? row]) async {
    final id = row?['id'] as String?;
    final result = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _EvaluationDialog(
        row: row,
        today: _today!,
        studentRevision: _revision,
        studentId: widget.studentId,
        call: _call,
        pending: id == null ? _pendingCreate : _pendingCorrections[id],
        onPending: (value) {
          if (id == null) {
            _pendingCreate = value;
          } else if (value == null) {
            _pendingCorrections.remove(id);
          } else {
            _pendingCorrections[id] = value;
          }
        },
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.pop(context, true);
      return;
    }
    if (result == 'saved')
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            row == null
                ? 'Evaluación registrada.'
                : 'Nota corregida; historial conservado.',
          ),
        ),
      );
    await _load(1);
  }

  Future<void> _history(Map<String, dynamic> row) async {
    final result = await Navigator.push<bool>(
      context,
      MaterialPageRoute(
        builder: (_) =>
            _EvaluationHistory(evaluationId: row['id'], call: _call),
      ),
    );
    if (!mounted) return;
    if (result == true) {
      Navigator.pop(context, true);
      return;
    }
    await _load(_page);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Theme.of(context).colorScheme.surfaceContainerLow,
    appBar: widget.embedded ? null : AppBar(title: const Text('Evaluaciones')),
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
                if (_name != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 16),
                    child: Text(
                      _name!,
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                  ),
                if (_loaded && _canCreate) ...[
                  FilledButton.icon(
                    key: const ValueKey('evaluation-create'),
                    onPressed: _busy ? null : () => _edit(),
                    icon: const Icon(Icons.add_chart),
                    label: Text(
                      _pendingCreate == null
                          ? 'Registrar evaluación'
                          : 'Reintentar registro pendiente',
                    ),
                  ),
                  const SizedBox(height: 16),
                ],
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
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  ),
                if (_loaded && _rows.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 16),
                    child: Text(
                      'Sin evaluaciones registradas para tu consulta.',
                    ),
                  ),
                for (final row in _rows)
                  Card.outlined(
                    margin: const EdgeInsets.only(bottom: 16),
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            row['criterion'],
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          Text(
                            'Nota: ${_grade(row['grade'])}',
                            style: Theme.of(context).textTheme.headlineSmall,
                          ),
                          const SizedBox(height: 12),
                          Text('Evaluación: ${row['evaluation_date_display']}'),
                          Text('Docente: ${row['author_name']}'),
                          Text('Grupo al registrar: ${row['group_name']}'),
                          const SizedBox(height: 8),
                          Text('Registro: ${row['created_at_display']}'),
                          if ((row['revision'] as int) > 0)
                            Text(
                              'Última corrección: ${row['updated_at_display']}',
                            ),
                          const SizedBox(height: 12),
                          Wrap(
                            spacing: 12,
                            runSpacing: 8,
                            children: [
                              TextButton.icon(
                                onPressed: _busy ? null : () => _history(row),
                                icon: const Icon(Icons.history),
                                label: const Text('Historial de nota'),
                              ),
                              if (row['can_correct'] == true)
                                OutlinedButton.icon(
                                  key: ValueKey(
                                    'evaluation-correct-${row['id']}',
                                  ),
                                  onPressed: _busy ? null : () => _edit(row),
                                  icon: const Icon(Icons.edit_outlined),
                                  label: const Text('Corregir nota'),
                                ),
                            ],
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

class _EvaluationDialog extends StatefulWidget {
  const _EvaluationDialog({
    this.row,
    required this.today,
    required this.studentRevision,
    required this.studentId,
    required this.call,
    required this.pending,
    required this.onPending,
  });
  final Map<String, dynamic>? row;
  final String today;
  final int studentRevision, studentId;
  final _Call call;
  final Map<String, Object>? pending;
  final void Function(Map<String, Object>?) onPending;
  @override
  State<_EvaluationDialog> createState() => _EvaluationDialogState();
}

class _EvaluationDialogState extends State<_EvaluationDialog> {
  final _form = GlobalKey<FormState>();
  final _criterion = TextEditingController(),
      _gradeInput = TextEditingController(),
      _reason = TextEditingController();
  late String _day;
  bool _busy = false, _stale = false;
  String? _error;
  Map<String, Object>? _pending;
  bool get _correcting => widget.row != null;
  bool get _editable => !_busy && _pending == null && !_stale;
  @override
  void initState() {
    super.initState();
    _pending = widget.pending;
    _day =
        (_pending?['evaluation_date'] as String?) ??
        widget.row?['evaluation_date'] ??
        widget.today;
    _criterion.text =
        (_pending?['criterion'] as String?) ?? widget.row?['criterion'] ?? '';
    _gradeInput.text = _grade(_pending?['grade'] ?? widget.row?['grade'] ?? '');
    _reason.text = (_pending?['reason'] as String?) ?? '';
  }

  @override
  void dispose() {
    _criterion.dispose();
    _gradeInput.dispose();
    _reason.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final value = await showDatePicker(
      context: context,
      initialDate: DateTime.parse(_day),
      firstDate: DateTime(1900),
      lastDate: DateTime.parse(widget.today),
    );
    if (mounted && value != null)
      setState(
        () => _day =
            '${value.year.toString().padLeft(4, '0')}-${value.month.toString().padLeft(2, '0')}-${value.day.toString().padLeft(2, '0')}',
      );
  }

  Future<void> _save() async {
    if (_busy || _stale) return;
    if (_pending == null) {
      if (!_form.currentState!.validate()) return;
      final grade = double.parse(_gradeInput.text.trim().replaceAll(',', '.'))
          .toStringAsFixed(1);
      if (_correcting && grade == widget.row!['grade']) {
        setState(() => _error = 'Escribe una nota diferente a la registrada.');
        return;
      }
      _pending = Map.unmodifiable({
        'request_id': newRequestId(),
        'grade': grade,
        if (_correcting) ...{
          'revision': widget.row!['revision'] as int,
          'reason': _reason.text.trim(),
        } else ...{
          'student_revision': widget.studentRevision,
          'evaluation_date': _day,
          'criterion': _criterion.text.trim(),
        },
      });
      widget.onPending(_pending);
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await widget.call(
        'POST',
        _correcting
            ? '/api/evaluaciones/${widget.row!['id']}/corregir/'
            : '/api/alumnas/${widget.studentId}/evaluaciones/',
        _pending,
      );
      if (!mounted) return;
      if (!_validRow(result) ||
          result['student_id'] != widget.studentId ||
          (_correcting && result['id'] != widget.row!['id']))
        throw const FormatException();
      widget.onPending(null);
      Navigator.pop(context, 'saved');
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        widget.onPending(null);
        Navigator.pop(context, 'expired');
        return;
      }
      setState(() {
        _error = _message(error);
        if (error is _Failure &&
            [400, 403, 404, 409, 422].contains(error.status)) {
          _pending = null;
          widget.onPending(null);
          _stale = error.status != 400 && error.status != 422;
        }
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: AlertDialog(
      title: Text(_correcting ? 'Corregir nota' : 'Registrar evaluación'),
      scrollable: true,
      content: SizedBox(
        width: 420,
        child: Form(
          key: _form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (_correcting) ...[
                Text(widget.row!['criterion']),
                Text('Nota registrada: ${_grade(widget.row!['grade'])}'),
                const SizedBox(height: 16),
              ] else ...[
                TextFormField(
                  key: const ValueKey('evaluation-criterion'),
                  controller: _criterion,
                  enabled: _editable,
                  maxLength: 150,
                  decoration: const InputDecoration(
                    labelText: 'Criterio evaluado',
                  ),
                  validator: (v) => v == null || v.trim().isEmpty
                      ? 'Indica el criterio evaluado.'
                      : null,
                ),
                const SizedBox(height: 12),
                OutlinedButton.icon(
                  key: const ValueKey('evaluation-date'),
                  onPressed: _editable ? _pickDate : null,
                  icon: const Icon(Icons.calendar_today_outlined),
                  label: Text('Fecha: ${_date(_day)}'),
                ),
                const SizedBox(height: 16),
              ],
              TextFormField(
                key: const ValueKey('evaluation-grade'),
                controller: _gradeInput,
                enabled: _editable,
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                decoration: const InputDecoration(
                  labelText: 'Nota (1,0–7,0)',
                  helperText: 'Hasta un decimal. Ejemplo: 5,5.',
                ),
                validator: (v) {
                  final text = (v ?? '').trim().replaceAll(',', '.');
                  final value = double.tryParse(text);
                  return !RegExp(r'^[1-7](\.[0-9])?$').hasMatch(text) ||
                          value == null ||
                          value < 1 ||
                          value > 7
                      ? 'Ingresa una nota de 1,0 a 7,0 con hasta un decimal.'
                      : null;
                },
              ),
              if (_correcting) ...[
                const SizedBox(height: 16),
                TextFormField(
                  key: const ValueKey('evaluation-reason'),
                  controller: _reason,
                  enabled: _editable,
                  maxLength: 300,
                  minLines: 2,
                  maxLines: 4,
                  decoration: const InputDecoration(
                    labelText: 'Motivo de corrección',
                    helperText: 'Evita datos de salud o información privada.',
                  ),
                  validator: (v) => v == null || v.trim().isEmpty
                      ? 'Indica el motivo de la corrección.'
                      : null,
                ),
              ],
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.only(top: 16),
                  child: Text(
                    _error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
              if (_pending != null && !_busy)
                const Padding(
                  padding: EdgeInsets.only(top: 12),
                  child: Text(
                    'El resultado puede estar pendiente. Reintentaremos el mismo envío para evitar duplicados.',
                  ),
                ),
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
            onPressed: () => Navigator.pop(context, 'reload'),
            child: const Text('Actualizar lista'),
          )
        else
          FilledButton(
            key: const ValueKey('evaluation-save'),
            onPressed: _busy ? null : _save,
            child: Text(
              _pending != null
                  ? 'Reintentar envío'
                  : _correcting
                  ? 'Guardar corrección'
                  : 'Guardar evaluación',
            ),
          ),
      ],
    ),
  );
}

class _EvaluationHistory extends StatefulWidget {
  const _EvaluationHistory({required this.evaluationId, required this.call});
  final String evaluationId;
  final _Call call;
  @override
  State<_EvaluationHistory> createState() => _EvaluationHistoryState();
}

class _EvaluationHistoryState extends State<_EvaluationHistory> {
  List<Map<String, dynamic>> _rows = [];
  String? _criterion, _error;
  int _page = 1;
  bool _busy = false, _next = false;
  @override
  void initState() {
    super.initState();
    _load(1);
  }

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _rows = [];
      _criterion = null;
      _error = null;
    });
    try {
      final body = await widget.call(
        'GET',
        '/api/evaluaciones/${widget.evaluationId}/historial/?page=$page',
      );
      if (!mounted) return;
      if (body['evaluation'] is! Map ||
          body['evaluation']['id'] != widget.evaluationId ||
          body['evaluation']['criterion'] is! String ||
          body['results'] is! List ||
          body['count'] is! int ||
          (body['next'] != null && body['next'] is! String))
        throw const FormatException();
      final rows = <Map<String, dynamic>>[];
      for (final row in body['results']) {
        if (row is! Map<String, dynamic> ||
            row['id'] is! int ||
            [
              'action',
              'after_grade',
              'actor_name',
              'effective_at_display',
              'created_at_display',
            ].any((key) => row[key] is! String) ||
            (row['before_grade'] != null && row['before_grade'] is! String) ||
            (row['reason'] != null && row['reason'] is! String))
          throw const FormatException();
        rows.add(row);
      }
      setState(() {
        _rows = rows;
        _criterion = body['evaluation']['criterion'];
        _page = page;
        _next = body['next'] != null;
      });
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, true);
        return;
      }
      setState(() => _error = _message(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Historial de nota')),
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
                if (_criterion != null)
                  Text(
                    _criterion!,
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                const SizedBox(height: 12),
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton(
                    onPressed: _busy ? null : () => _load(_page),
                    child: const Text('Actualizar'),
                  ),
                ),
                if (_busy) const LinearProgressIndicator(),
                if (_error != null)
                  Text(
                    _error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                for (final row in _rows)
                  Card.outlined(
                    margin: const EdgeInsets.only(bottom: 16),
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            row['before_grade'] == null
                                ? 'Registro inicial: ${_grade(row['after_grade'])}'
                                : '${_grade(row['before_grade'])} → ${_grade(row['after_grade'])}',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          Text('Docente: ${row['actor_name']}'),
                          Text('Fecha: ${row['effective_at_display']}'),
                          if (row['reason'] != null) ...[
                            const SizedBox(height: 8),
                            Text('Motivo: ${row['reason']}'),
                          ],
                        ],
                      ),
                    ),
                  ),
                if (_page > 1 || _next)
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
