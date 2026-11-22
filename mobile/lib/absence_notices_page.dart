import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

String _errorText(Object error) {
  if (error is _Failure) {
    if (error.status == 403)
      return 'No tienes permiso para registrar o consultar estos avisos.';
    if (error.status == 409)
      return 'El envío ya existe o cambió. Actualiza y consulta los avisos registrados.';
    if (error.status == 400) return 'Revisa la alumna y las fechas del aviso.';
  }
  return 'No pudimos confirmar el resultado. Comprueba la conexión y vuelve a intentar.';
}

String _iso(DateTime value) =>
    '${value.year.toString().padLeft(4, '0')}-${value.month.toString().padLeft(2, '0')}-${value.day.toString().padLeft(2, '0')}';
String _display(String value) => value.split('-').reversed.join('/');
bool _validNotice(Map<String, dynamic> row) =>
    row['id'] is String &&
    row['student_id'] is int &&
    row['periods'] is List &&
    (row['periods'] as List).isNotEmpty &&
    [
      'student_name',
      'author_name',
      'reported_at_display',
      'timing_name',
      'scope_label',
    ].every((key) => row[key] is String) &&
    (row['reason'] == null || row['reason'] is String) &&
    (row['periods'] as List).every(
      (period) =>
          period is Map &&
          [
            'from_date',
            'to_date',
            'from_date_display',
            'to_date_display',
          ].every((key) => period[key] is String),
    );
typedef _Call = Future<Map<String, dynamic>> Function(
  String method, [
  Map<String, Object>? data,
]);

class AbsenceNoticesPage extends StatefulWidget {
  const AbsenceNoticesPage({
    super.key,
    required this.accessToken,
    this.initialStudentId,
    this.clientFactory,
  });
  final String accessToken;
  final int? initialStudentId;
  final http.Client Function()? clientFactory;
  @override
  State<AbsenceNoticesPage> createState() => _AbsenceNoticesPageState();
}

class _AbsenceNoticesPageState extends State<AbsenceNoticesPage> {
  late final http.Client _client;
  List<Map<String, dynamic>> _rows = [], _students = [];
  Map<String, Object>? _pending;
  String? _today, _error;
  int? _selected;
  int _page = 1;
  bool _busy = false, _loaded = false, _canCreate = false, _next = false;
  @override
  void initState() {
    super.initState();
    _selected = widget.initialStudentId;
    _client = widget.clientFactory?.call() ?? http.Client();
    _load(1);
  }

  @override
  void dispose() {
    _client.close();
    _pending = null;
    super.dispose();
  }

  Future<Map<String, dynamic>> _request(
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
      _students = [];
      _canCreate = false;
      _error = null;
    });
    try {
      final path = Uri(
        path: '/api/ausencias/',
        queryParameters: {
          'page': '$page',
          if (_selected != null) 'student_id': '$_selected',
        },
      ).toString();
      final body = await _request('GET', path);
      if (!mounted) return;
      if (body['students'] is! List ||
          body['results'] is! List ||
          body['can_create'] is! bool ||
          body['today'] is! String ||
          body['count'] is! int ||
          (body['next'] != null && body['next'] is! String))
        throw const FormatException();
      final students = <Map<String, dynamic>>[],
          rows = <Map<String, dynamic>>[];
      for (final student in body['students']) {
        if (student is! Map<String, dynamic> ||
            student['id'] is! int ||
            student['name'] is! String ||
            student['can_notify'] is! bool)
          throw const FormatException();
        students.add(student);
      }
      if (_selected != null && !students.any((s) => s['id'] == _selected))
        throw const FormatException();
      for (final row in body['results']) {
        if (row is! Map<String, dynamic> || !_validNotice(row))
          throw const FormatException();
        rows.add(row);
      }
      setState(() {
        _students = students;
        _rows = rows;
        _canCreate = body['can_create'];
        _today = body['today'];
        _next = body['next'] != null;
        _page = page;
        _loaded = true;
      });
    } catch (error) {
      if (!mounted) return;
      if (error is _Failure && error.status == 401) {
        Navigator.pop(context, true);
        return;
      }
      setState(() => _error = _errorText(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _create() async {
    final students = _students.where((s) => s['can_notify'] == true).toList();
    if (_pending != null &&
        !students.any((s) => s['id'] == _pending!['student_id'])) {
      setState(
        () => _error = 'Los permisos del aviso pendiente cambiaron. Consulta su estado con Administración.',
      );
      return;
    }
    final result = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _AbsenceDialog(
        students: students,
        today: _today!,
        initialStudentId: _selected,
        pending: _pending,
        onPending: (value) => _pending = value,
        call: (method, [data]) => _request(method, '/api/ausencias/', data),
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.pop(context, true);
      return;
    }
    if (result == 'saved')
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Aviso registrado. La asistencia docente se conserva.'),
        ),
      );
    await _load(1);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Theme.of(context).colorScheme.surfaceContainerLow,
    appBar: AppBar(title: const Text('Avisos de ausencia')),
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
                const Text(
                  'Son avisos informativos: no cambian la asistencia registrada por la docente.',
                ),
                const SizedBox(height: 16),
                if (_loaded) ...[
                  DropdownButtonFormField<int>(
                    key: ValueKey('absence-filter-$_selected'),
                    initialValue: _selected ?? 0,
                    isExpanded: true,
                    decoration: const InputDecoration(labelText: 'Alumna'),
                    items: [
                      const DropdownMenuItem(
                        value: 0,
                        child: Text('Todas las alumnas autorizadas'),
                      ),
                      for (final student in _students)
                        DropdownMenuItem(
                          value: student['id'] as int,
                          child: Text(student['name']),
                        ),
                    ],
                    onChanged: _busy
                        ? null
                        : (id) {
                            setState(() => _selected = id == 0 ? null : id);
                            _load(1);
                          },
                  ),
                  const SizedBox(height: 16),
                  if (_canCreate)
                    FilledButton.icon(
                      key: const ValueKey('absence-create'),
                      onPressed: _busy ? null : _create,
                      icon: const Icon(Icons.event_note_outlined),
                      label: Text(
                        _pending == null
                            ? 'Registrar aviso'
                            : 'Reintentar aviso pendiente',
                      ),
                    )
                  else
                    const Text(
                      'Solo un apoderado con tutela vigente y facultad para justificar puede registrar avisos.',
                    ),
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
                  const Text('No hay avisos de ausencia para esta consulta.'),
                for (final row in _rows)
                  Card.outlined(
                    margin: const EdgeInsets.only(bottom: 16),
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            row['student_name'],
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          Text(row['scope_label']),
                          for (final period in row['periods'])
                            Text(
                              '${period['from_date_display']} – ${period['to_date_display']}',
                            ),
                          const SizedBox(height: 12),
                          Text(row['timing_name']),
                          Text('Registrado: ${row['reported_at_display']}'),
                          Text('Apoderado: ${row['author_name']}'),
                          if (row['reason'] != null && row['reason'] != '') ...[
                            const SizedBox(height: 12),
                            Text('Motivo: ${row['reason']}'),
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
    ),
  );
}

class _AbsenceDialog extends StatefulWidget {
  const _AbsenceDialog({
    required this.students,
    required this.today,
    required this.initialStudentId,
    required this.pending,
    required this.onPending,
    required this.call,
  });
  final List<Map<String, dynamic>> students;
  final String today;
  final int? initialStudentId;
  final Map<String, Object>? pending;
  final void Function(Map<String, Object>?) onPending;
  final _Call call;
  @override
  State<_AbsenceDialog> createState() => _AbsenceDialogState();
}

class _AbsenceDialogState extends State<_AbsenceDialog> {
  final _form = GlobalKey<FormState>();
  final _reason = TextEditingController();
  Map<String, Object>? _pending;
  int? _studentId;
  late String _from, _to;
  bool _busy = false, _stale = false;
  String? _error;
  bool get _editable => !_busy && _pending == null && !_stale;
  @override
  void initState() {
    super.initState();
    _pending = widget.pending;
    _studentId =
        _pending?['student_id'] as int? ??
        (widget.students.any((s) => s['id'] == widget.initialStudentId)
            ? widget.initialStudentId
            : null);
    _from = _pending?['from_date'] as String? ?? widget.today;
    _to = _pending?['to_date'] as String? ?? widget.today;
    _reason.text = _pending?['reason'] as String? ?? '';
  }

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _dates() async {
    final today = DateTime.parse(widget.today);
    final range = await showDateRangePicker(
      context: context,
      firstDate: DateTime(1900),
      lastDate: DateTime(today.year, today.month, today.day + 365),
      initialDateRange: DateTimeRange(
        start: DateTime.parse(_from),
        end: DateTime.parse(_to),
      ),
    );
    if (!mounted || range == null) return;
    final days = DateTime.utc(range.end.year, range.end.month, range.end.day)
        .difference(
          DateTime.utc(range.start.year, range.start.month, range.start.day),
        )
        .inDays;
    if (days > 365) {
      setState(() => _error = 'Selecciona hasta 366 días por aviso.');
      return;
    }
    setState(() {
      _from = _iso(range.start);
      _to = _iso(range.end);
      _error = null;
    });
  }

  Future<void> _save() async {
    if (_busy || _stale) return;
    if (_pending == null) {
      if (!_form.currentState!.validate()) return;
      _pending = Map.unmodifiable({
        'request_id': newRequestId(),
        'student_id': _studentId!,
        'from_date': _from,
        'to_date': _to,
        'reason': _reason.text.trim(),
      });
      widget.onPending(_pending);
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await widget.call('POST', _pending);
      if (!mounted) return;
      if (!_validNotice(result) ||
          result['student_id'] != _pending!['student_id'])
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
        _error = _errorText(error);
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
      title: const Text('Registrar aviso de ausencia'),
      scrollable: true,
      content: SizedBox(
        width: 420,
        child: Form(
          key: _form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              DropdownButtonFormField<int>(
                key: const ValueKey('absence-student'),
                initialValue: _studentId,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Alumna'),
                items: [
                  for (final student in widget.students)
                    DropdownMenuItem(
                      value: student['id'] as int,
                      child: Text(student['name']),
                    ),
                ],
                onChanged: _editable
                    ? (value) => setState(() => _studentId = value)
                    : null,
                validator: (value) =>
                    value == null ? 'Selecciona una alumna autorizada.' : null,
              ),
              const SizedBox(height: 16),
              OutlinedButton.icon(
                key: const ValueKey('absence-dates'),
                onPressed: _editable ? _dates : null,
                icon: const Icon(Icons.date_range_outlined),
                label: Text('${_display(_from)} – ${_display(_to)}'),
              ),
              const SizedBox(height: 12),
              const Text(
                'Puedes informar fechas pasadas o futuras. El registro conserva la fecha real del aviso.',
              ),
              const SizedBox(height: 16),
              TextFormField(
                key: const ValueKey('absence-reason'),
                controller: _reason,
                enabled: _editable,
                maxLength: 300,
                minLines: 2,
                maxLines: 4,
                decoration: const InputDecoration(
                  labelText: 'Motivo (opcional)',
                  helperMaxLines: 3,
                  helperText: 'No incluyas diagnósticos ni datos de salud. No se requieren certificados.',
                ),
              ),
              const SizedBox(height: 8),
              const Text(
                'Este aviso no crea una ausencia ni cambia marcas de asistencia.',
              ),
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
                    'Resultado pendiente: reintentaremos el mismo aviso para evitar duplicados.',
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
            child: const Text('Consultar avisos'),
          )
        else
          FilledButton(
            key: const ValueKey('absence-save'),
            onPressed: _busy ? null : _save,
            child: Text(
              _pending == null ? 'Registrar aviso' : 'Reintentar envío',
            ),
          ),
      ],
    ),
  );
}
