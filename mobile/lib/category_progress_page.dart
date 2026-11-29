import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';
import 'student_categories.dart';

class _Failure implements Exception {
  const _Failure(this.status);
  final int status;
}

String _errorText(Object error) {
  if (error is _Failure) {
    if (error.status == 403)
      return 'Tu cuenta no tiene permiso para consultar o cambiar esta categoría.';
    if (error.status == 409)
      return 'La ficha cambió o la categoría no se puede modificar. Actualiza antes de continuar.';
    if (error.status == 400)
      return 'Selecciona otra categoría e indica el motivo.';
  }
  return 'No pudimos confirmar la operación. Revisa la conexión y vuelve a intentar.';
}

bool _category(Object? value) =>
    value == null ||
    (value is Map && value['code'] is String && value['name'] is String);
bool _student(Object? value, int id) =>
    value is Map &&
    value['id'] == id &&
    value['display_name'] is String &&
    value['revision'] is int &&
    (value['category'] == null || value['category'] is String) &&
    (value['category_name'] == null || value['category_name'] is String);
typedef _Call = Future<Map<String, dynamic>> Function(
  String method, [
  Map<String, Object>? data,
]);

class CategoryProgressPage extends StatefulWidget {
  const CategoryProgressPage({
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
  State<CategoryProgressPage> createState() => _CategoryProgressPageState();
}

class _CategoryProgressPageState extends State<CategoryProgressPage> {
  late final http.Client _client;
  Map<String, dynamic>? _studentData;
  List<StudentCategoryChoice> _choices = [];
  List<Map<String, dynamic>> _rows = [];
  Map<String, Object>? _pending;
  bool _busy = false, _loaded = false, _canChange = false, _next = false;
  int _page = 1;
  String? _error;
  @override
  void initState() {
    super.initState();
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
    if (response.statusCode != 200) throw _Failure(response.statusCode);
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
      _studentData = null;
      _choices = [];
      _canChange = false;
      _error = null;
    });
    try {
      final body = await _request(
        'GET',
        '/api/alumnas/${widget.studentId}/categoria/?page=$page',
      );
      if (!mounted) return;
      if (!_student(body['student'], widget.studentId) ||
          body['can_change'] is! bool ||
          body['results'] is! List ||
          body['count'] is! int ||
          (body['next'] != null && body['next'] is! String))
        throw const FormatException();
      final choices = parseStudentCategories(body['categories']);
      final rows = <Map<String, dynamic>>[];
      for (final row in body['results']) {
        if (row is! Map<String, dynamic> ||
            row['id'] is! int ||
            !_category(row['before']) ||
            !_category(row['after']) ||
            [
              'source',
              'source_name',
              'actor_name',
              'created_at_display',
            ].any((key) => row[key] is! String) ||
            (row['reason'] != null && row['reason'] is! String))
          throw const FormatException();
        rows.add(row);
      }
      setState(() {
        _studentData = Map<String, dynamic>.from(body['student']);
        _choices = choices;
        _rows = rows;
        _canChange = body['can_change'];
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

  Future<void> _change() async {
    final result = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _CategoryDecisionDialog(
        student: _studentData!,
        studentId: widget.studentId,
        choices: _choices,
        pending: _pending,
        onPending: (value) => _pending = value,
        call: (method, [data]) => _request(
          method,
          '/api/alumnas/${widget.studentId}/categoria/',
          data,
        ),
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
          content: Text('Categoría actualizada; grupo conservado.'),
        ),
      );
    await _load(1);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: Theme.of(context).colorScheme.surfaceContainerLow,
    appBar: widget.embedded
        ? null
        : AppBar(title: const Text('Categoría e historial')),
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
                if (_studentData != null) ...[
                  Text(
                    _studentData!['display_name'],
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                  const SizedBox(height: 16),
                  Card.outlined(
                    margin: const EdgeInsets.only(bottom: 16),
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            'Categoría actual: ${_studentData!['category_name'] ?? 'Sin categoría registrada'}',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          const Text(
                            'La categoría deportiva es independiente del grupo de entrenamiento.',
                          ),
                          if (_studentData!['category'] == null) ...[
                            const SizedBox(height: 12),
                            const Text(
                              'Administración debe registrar primero la categoría inicial confirmada.',
                            ),
                          ],
                          if (_canChange) ...[
                            const SizedBox(height: 16),
                            FilledButton.icon(
                              key: const ValueKey('category-change'),
                              onPressed: _busy ? null : _change,
                              icon: const Icon(Icons.trending_up),
                              label: Text(
                                _pending == null
                                    ? 'Cambiar categoría'
                                    : 'Reintentar cambio pendiente',
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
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
                if (_loaded) ...[
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: Text(
                      'Historial de categoría',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                  if (_rows.isEmpty)
                    const Text('Sin cambios de categoría registrados.'),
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
                            '${row['before']?['name'] ?? 'Sin categoría registrada'} → ${row['after']?['name'] ?? 'Sin categoría registrada'}',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          Text('${row['source_name']} · ${row['actor_name']}'),
                          Text('Registro: ${row['created_at_display']}'),
                          if (row['reason'] != null) ...[
                            const SizedBox(height: 8),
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

class _CategoryDecisionDialog extends StatefulWidget {
  const _CategoryDecisionDialog({
    required this.student,
    required this.studentId,
    required this.choices,
    required this.pending,
    required this.onPending,
    required this.call,
  });
  final Map<String, dynamic> student;
  final int studentId;
  final List<StudentCategoryChoice> choices;
  final Map<String, Object>? pending;
  final void Function(Map<String, Object>?) onPending;
  final _Call call;
  @override
  State<_CategoryDecisionDialog> createState() =>
      _CategoryDecisionDialogState();
}

class _CategoryDecisionDialogState extends State<_CategoryDecisionDialog> {
  final _form = GlobalKey<FormState>();
  final _reason = TextEditingController();
  String? _selected, _error;
  Map<String, Object>? _pending;
  bool _busy = false, _stale = false;
  bool get _editable => !_busy && _pending == null && !_stale;
  @override
  void initState() {
    super.initState();
    _pending = widget.pending;
    _selected = _pending?['category'] as String?;
    _reason.text = _pending?['reason'] as String? ?? '';
  }

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_busy || _stale) return;
    if (_pending == null) {
      if (!_form.currentState!.validate()) return;
      _pending = Map.unmodifiable({
        'request_id': newRequestId(),
        'revision': widget.student['revision'] as int,
        'category': _selected!,
        'reason': _reason.text.trim(),
      });
      widget.onPending(_pending);
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final body = await widget.call('POST', _pending);
      if (!mounted) return;
      if (!_student(body['student'], widget.studentId) ||
          body['student']['category'] is! String)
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
      title: const Text('Cambiar categoría'),
      scrollable: true,
      content: SizedBox(
        width: 420,
        child: Form(
          key: _form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(widget.student['display_name']),
              const SizedBox(height: 12),
              Text('Categoría actual: ${widget.student['category_name']}'),
              const SizedBox(height: 16),
              DropdownButtonFormField<String>(
                key: const ValueKey('category-decision-choice'),
                initialValue: _selected,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Nueva categoría'),
                items: [
                  for (final item in widget.choices)
                    DropdownMenuItem(
                      value: item.code,
                      enabled:
                          item.code != widget.student['category'] ||
                          item.code == _selected,
                      child: Text(item.name),
                    ),
                ],
                onChanged: _editable
                    ? (value) => setState(() => _selected = value)
                    : null,
                validator: (value) =>
                    value == null || value == widget.student['category']
                    ? 'Selecciona una categoría diferente.'
                    : null,
              ),
              const SizedBox(height: 16),
              TextFormField(
                key: const ValueKey('category-decision-reason'),
                controller: _reason,
                enabled: _editable,
                minLines: 2,
                maxLines: 4,
                maxLength: 300,
                decoration: const InputDecoration(
                  labelText: 'Fundamento deportivo',
                  helperText: 'Describe el motivo; evita datos de salud o información privada.',
                ),
                validator: (value) => value == null || value.trim().isEmpty
                    ? 'Indica el fundamento deportivo.'
                    : null,
              ),
              const SizedBox(height: 12),
              const Text(
                'Esta decisión conserva el grupo de entrenamiento y las evaluaciones anteriores.',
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
                    'Resultado pendiente: reintentaremos el mismo envío para evitar duplicados.',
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
            child: const Text('Actualizar ficha'),
          )
        else
          FilledButton(
            key: const ValueKey('category-decision-save'),
            onPressed: _busy ? null : _save,
            child: Text(
              _pending == null ? 'Confirmar cambio' : 'Reintentar envío',
            ),
          ),
      ],
    ),
  );
}
