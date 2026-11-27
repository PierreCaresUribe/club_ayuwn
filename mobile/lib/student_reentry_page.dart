import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'request_id.dart';
import 'student_categories.dart';
import 'student_identity_fields.dart';

typedef _Ref = ({int id, String name, List<int> groups});

class _Failure implements Exception {
  const _Failure(this.status, this.message, [this.details]);
  final dynamic details;
  final int status;
  final String message;
}

class StudentReentryPage extends StatefulWidget {
  const StudentReentryPage({
    super.key,
    required this.accessToken,
    required this.studentId,
    this.clientFactory,
  });
  final String accessToken;
  final int studentId;
  final http.Client Function()? clientFactory;
  @override
  State<StudentReentryPage> createState() => _StudentReentryPageState();
}

class _StudentReentryPageState extends State<StudentReentryPage> {
  final _form = GlobalKey<FormState>();
  final _reason = TextEditingController();
  final _guardianText = TextEditingController();
  final _identity = StudentIdentityControllers();
  final _review = DuplicateReviewState();
  late final http.Client _client;
  bool _busy = false, _loaded = false, _confirmed = false;
  String? _error, _name, _previousEnrollment, _category;
  int? _revision, _group, _guardian, _teacher;
  DateTime? _today, _confirmationDate;
  List<_Ref> _groups = [], _guardians = [], _teachers = [];
  List<StudentCategoryChoice> _categories = [];
  Map<String, Object>? _pending;
  bool get _editable => !_busy && _pending == null;

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _guardianText.addListener(_checkGuardian);
    for (final controller in _identity.all) {
      controller.addListener(_clearReview);
    }
    _run(_load);
  }

  void _checkGuardian() {
    if (_guardian != null &&
        !_guardians.any(
          (item) => item.id == _guardian && item.name == _guardianText.text,
        )) {
      setState(() => _guardian = null);
    }
  }

  void _clearReview() {
    if (_loaded && !_busy && _pending == null && _review.candidates.isNotEmpty)
      setState(_review.clear);
  }

  @override
  void dispose() {
    for (final controller in _identity.all) {
      controller.removeListener(_clearReview);
    }
    _identity.dispose();
    _review.reason.dispose();
    _client.close();
    _reason.dispose();
    _guardianText.removeListener(_checkGuardian);
    _guardianText.dispose();
    super.dispose();
  }

  Future<dynamic> _call(String method, [Map<String, Object>? data]) async {
    final request =
        http.Request(
            method,
            apiUri('/api/alumnas/${widget.studentId}/reingreso/'),
          )
          ..followRedirects = false
          ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    if (data != null) {
      request.headers['Content-Type'] = 'application/json; charset=utf-8';
      request.body = jsonEncode(data);
    }
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 30));
    if (response.statusCode != 200) {
      String message = 'No se pudo completar la operación.';
      dynamic details;
      if (response.statusCode == 400 || response.statusCode == 409) {
        final body = jsonDecode(utf8.decode(response.bodyBytes));
        details = body;
        if (body is Map && body.isNotEmpty) {
          final value = body.values.first;
          if (value is String) message = value;
          if (value is List && value.isNotEmpty && value.first is String)
            message = value.first as String;
        }
      }
      throw _Failure(response.statusCode, message, details);
    }
    return jsonDecode(utf8.decode(response.bodyBytes));
  }

  Future<void> _run(Future<void> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
    } on _Failure catch (error) {
      if (!mounted) return;
      if (error.status == 401) {
        Navigator.pop(context, 'expired');
        return;
      }
      setState(() {
        _review.read(error.details);
        if (error.status == 400 || error.status == 403 || error.status == 409)
          _pending = null;
        if (error.status == 403 ||
            (error.status == 409 && _review.candidates.isEmpty))
          _loaded = false;
        _error = error.status == 403
            ? 'Tu cuenta no tiene permiso para registrar reingresos.'
            : error.message;
      });
    } on TimeoutException {
      _connectionError();
    } on http.ClientException {
      _connectionError();
    } on FormatException {
      if (mounted)
        setState(() => _error = 'La respuesta del servidor es inválida.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _connectionError() {
    if (mounted)
      setState(
        () => _error = _pending == null ? 'No se pudo conectar al servidor.' : 'No pudimos confirmar el reingreso. Reintenta el mismo envío o vuelve a la ficha y comprueba su estado.',
      );
  }

  List<_Ref> _refs(dynamic data, {bool teachers = false}) {
    if (data is! List) throw const FormatException();
    return [
      for (final entry in data)
        switch (entry) {
          {'id': final int id, 'name': final String name} => (
            id: id,
            name: name,
            groups: teachers
                ? List<int>.from(entry['group_ids'] as List)
                : <int>[],
          ),
          _ => throw const FormatException(),
        },
    ];
  }

  Future<void> _load() async {
    final data = await _call('GET');
    if (data case {
      'student_name': final String name,
      'revision': final int revision,
      'previous_enrollment_id': final String previous,
      'today': final String today,
    }) {
      final groups = _refs(data['groups']),
          guardians = _refs(data['guardians']),
          teachers = _refs(data['teachers'], teachers: true);
      final categories = parseStudentCategories(data['categories']);
      final serverDate = DateTime.tryParse(today);
      if (serverDate == null || revision < 0) throw const FormatException();
      if (!mounted) return;
      setState(() {
        _name = name;
        _identity.load(data['profile']);
        _review.clear();
        _revision = revision;
        _previousEnrollment = previous;
        _today = serverDate;
        _groups = groups;
        _guardians = guardians;
        _teachers = teachers;
        _categories = categories;
        _group = null;
        _guardian = null;
        _teacher = null;
        _category = null;
        _confirmationDate = null;
        _confirmed = false;
        _pending = null;
        _loaded = true;
        _reason.clear();
        _guardianText.clear();
      });
      return;
    }
    throw const FormatException();
  }

  Future<void> _chooseDate() async {
    if (!_editable || _today == null) return;
    final date = await showDatePicker(
      context: context,
      initialDate: _confirmationDate ?? _today!,
      firstDate: DateTime(1900),
      lastDate: _today!,
      helpText: 'Fecha de confirmación docente',
    );
    if (date != null && mounted)
      setState(() {
        _confirmationDate = date;
        _confirmed = false;
      });
  }

  Future<void> _save() async {
    if (_busy) return;
    if (_pending == null) {
      if (!_form.currentState!.validate()) return;
      if (_guardian == null || _confirmationDate == null || !_confirmed) {
        setState(
          () => _error = 'Selecciona el apoderado, la fecha y confirma que recibiste la decisión docente.',
        );
        return;
      }
      final day = _confirmationDate!;
      _pending = Map.unmodifiable({
        'request_id': newRequestId(),
        'revision': _revision!,
        'previous_enrollment_id': _previousEnrollment!,
        'guardian_id': _guardian!,
        'group_id': _group!,
        'category': _category!,
        'confirmed_by_id': _teacher!,
        'confirmation_date':
            '${day.year.toString().padLeft(4, '0')}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}',
        'confirmation_received': true,
        'reason': _reason.text.trim(),
        ..._identity.payload,
        ..._review.payload,
      });
    }
    await _run(() async {
      final data = await _call('POST', _pending!);
      if (data
          case {
            'id': final int id,
            'enrollment_id': final String enrollment,
            'status': 'habilitada',
          }
          when id == widget.studentId && enrollment != _previousEnrollment) {
        _pending = null;
        if (mounted) Navigator.pop(context, 'reenrolled');
        return;
      }
      throw const FormatException();
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Registrar reingreso')),
    body: SafeArea(
      child: Align(
        alignment: Alignment.topCenter,
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(20),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: Card.outlined(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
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
                    if (!_loaded && !_busy)
                      OutlinedButton(
                        onPressed: () => _run(_load),
                        child: const Text('Recargar datos'),
                      ),
                    if (_loaded)
                      Form(
                        key: _form,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(
                              _name!,
                              style: Theme.of(context).textTheme.titleLarge,
                            ),
                            const SizedBox(height: 12),
                            const Text(
                              'Se conserva la ficha y se crea otra matrícula. Debes revisar nuevamente el apoderado y registrar la confirmación recibida de la docente.',
                            ),
                            const SizedBox(height: 20),
                            StudentIdentityFields(
                              values: _identity,
                              includeAddress: false,
                              enabled: _editable,
                              today: _today,
                            ),
                            const SizedBox(height: 16),
                            DuplicateReviewPanel(
                              review: _review,
                              enabled: _editable,
                            ),
                            const SizedBox(height: 20),
                            DropdownMenu<int>(
                              key: const ValueKey('reentry-guardian'),
                              controller: _guardianText,
                              expandedInsets: EdgeInsets.zero,
                              enableFilter: true,
                              requestFocusOnTap: true,
                              menuHeight: 240,
                              enabled: _editable,
                              label: const Text('Apoderado principal'),
                              dropdownMenuEntries: [
                                for (final person in _guardians)
                                  DropdownMenuEntry(
                                    value: person.id,
                                    label: person.name,
                                  ),
                              ],
                              onSelected: (value) =>
                                  setState(() => _guardian = value),
                            ),
                            const SizedBox(height: 16),
                            StudentAddressFields(
                              values: _identity,
                              enabled: _editable,
                              guardianSelected: _guardian != null,
                            ),
                            const SizedBox(height: 20),
                            DropdownButtonFormField<int>(
                              key: const ValueKey('reentry-group'),
                              isExpanded: true,
                              decoration: const InputDecoration(
                                labelText: 'Grupo de reingreso',
                              ),
                              items: [
                                for (final group in _groups)
                                  DropdownMenuItem(
                                    value: group.id,
                                    child: Text(group.name),
                                  ),
                              ],
                              onChanged: _editable
                                  ? (value) => setState(() {
                                      if (_group != value) {
                                        _group = value;
                                        _teacher = null;
                                        _confirmed = false;
                                      }
                                    })
                                  : null,
                              validator: (value) =>
                                  value == null ? 'Selecciona un grupo.' : null,
                            ),
                            const SizedBox(height: 20),
                            DropdownButtonFormField<String>(
                              key: const ValueKey('reentry-category'),
                              isExpanded: true,
                              decoration: const InputDecoration(
                                labelText:
                                    'Categoría confirmada por la docente',
                              ),
                              items: [
                                for (final category in _categories)
                                  DropdownMenuItem(
                                    value: category.code,
                                    child: Text(category.name),
                                  ),
                              ],
                              onChanged: _editable
                                  ? (value) => setState(() {
                                      _category = value;
                                      _confirmed = false;
                                    })
                                  : null,
                              validator: (value) => value == null
                                  ? 'Selecciona la categoría confirmada.'
                                  : null,
                            ),
                            const SizedBox(height: 20),
                            DropdownButtonFormField<int>(
                              key: ValueKey('reentry-teacher-$_group'),
                              isExpanded: true,
                              decoration: const InputDecoration(
                                labelText: 'Docente que confirmó el nivel',
                              ),
                              items: [
                                for (final teacher in _teachers.where(
                                  (item) => item.groups.contains(_group),
                                ))
                                  DropdownMenuItem(
                                    value: teacher.id,
                                    child: Text(teacher.name),
                                  ),
                              ],
                              onChanged: _editable && _group != null
                                  ? (value) => setState(() {
                                      _teacher = value;
                                      _confirmed = false;
                                    })
                                  : null,
                              validator: (value) => value == null
                                  ? 'Selecciona la docente.'
                                  : null,
                            ),
                            const SizedBox(height: 16),
                            OutlinedButton.icon(
                              key: const ValueKey('reentry-date'),
                              onPressed: _editable ? _chooseDate : null,
                              icon: const Icon(Icons.calendar_month_outlined),
                              label: Text(
                                _confirmationDate == null
                                    ? 'Fecha de confirmación docente'
                                    : '${_confirmationDate!.day.toString().padLeft(2, '0')}/${_confirmationDate!.month.toString().padLeft(2, '0')}/${_confirmationDate!.year}',
                              ),
                            ),
                            CheckboxListTile(
                              key: const ValueKey('reentry-confirmed'),
                              contentPadding: EdgeInsets.zero,
                              value: _confirmed,
                              onChanged: _editable
                                  ? (value) => setState(
                                      () => _confirmed = value == true,
                                    )
                                  : null,
                              title: const Text(
                                'Recibí la confirmación de esta docente sobre la categoría indicada.',
                              ),
                              subtitle: const Text(
                                'Administración registra la decisión; no decide el nivel deportivo.',
                              ),
                            ),
                            const SizedBox(height: 12),
                            TextFormField(
                              key: const ValueKey('reentry-reason'),
                              controller: _reason,
                              enabled: _editable,
                              maxLength: 300,
                              maxLines: 3,
                              decoration: const InputDecoration(
                                labelText: 'Motivo del reingreso',
                              ),
                              validator: (value) =>
                                  value == null || value.trim().isEmpty
                                  ? 'Escribe el motivo.'
                                  : null,
                            ),
                            const SizedBox(height: 20),
                            FilledButton(
                              key: const ValueKey('confirm-reentry'),
                              onPressed:
                                  _busy ||
                                      (_review.candidates.isNotEmpty &&
                                          !_review.canOverride)
                                  ? null
                                  : _save,
                              child: Text(
                                _pending == null
                                    ? 'Registrar reingreso'
                                    : 'Reintentar el mismo reingreso',
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}
