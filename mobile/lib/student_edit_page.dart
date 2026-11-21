import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'student_categories.dart';
import 'request_id.dart';
import 'student_withdrawal_dialog.dart';
import 'student_reentry_page.dart';
import 'student_identity_fields.dart';

typedef _Group = ({int id, String name});

class _RequestFailed implements Exception {
  const _RequestFailed(this.status, this.errors, [this.details]);
  final dynamic details;
  final int status;
  final Map<String, String> errors;
}

class StudentEditPage extends StatefulWidget {
  const StudentEditPage({
    super.key,
    required this.accessToken,
    required this.studentId,
    this.clientFactory,
  });

  final String accessToken;
  final int studentId;
  final http.Client Function()? clientFactory;

  @override
  State<StudentEditPage> createState() => _StudentEditPageState();
}

class _StudentEditPageState extends State<StudentEditPage> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _groupReason = TextEditingController();
  final _identity = StudentIdentityControllers();
  final _review = DuplicateReviewState();
  DateTime? _today;
  late final http.Client _client;
  List<StudentCategoryChoice> _categories = [];
  String? _categoryName;
  bool _canAssignCategory = false;
  String? _enrollmentStatus;
  String? _enrollmentStartsAt;
  String? _enrollmentEndsAt;
  String? _enrollmentId;
  bool _isWithdrawn = false;
  bool _canWithdraw = false;
  bool _canReenroll = false;
  Map<String, Object>? _pendingWithdrawal;
  bool get _canEdit =>
      !_busy && !_needsReload && !_isWithdrawn && _pendingWithdrawal == null;
  List<_Group> _groups = [];
  int? _group;
  int? _loadedGroup;
  int? _revision;
  bool _busy = false;
  bool _loaded = false;
  bool _needsReload = false;
  bool _forbidden = false;
  String? _error;
  Map<String, String> _fieldErrors = {};

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    for (final controller in [_name, ..._identity.all]) {
      controller.addListener(_clearReview);
    }
    _run(_load);
  }

  @override
  void dispose() {
    for (final controller in [_name, ..._identity.all]) {
      controller.removeListener(_clearReview);
    }
    _identity.dispose();
    _review.reason.dispose();
    _name.dispose();
    _groupReason.dispose();
    _client.close();
    super.dispose();
  }

  void _clearReview() {
    if (_loaded && !_busy && _review.candidates.isNotEmpty)
      setState(_review.clear);
  }

  Future<http.Response> _request(
    String method, {
    Map<String, Object>? body,
    bool initialCategory = false,
    bool withdrawal = false,
  }) async {
    final request =
        http.Request(
            method,
            apiUri(
              '/api/alumnas/${widget.studentId}/${withdrawal
                  ? 'retirar/'
                  : initialCategory
                  ? 'categoria-inicial/'
                  : ''}',
            ),
          )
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
      final errors = <String, String>{};
      dynamic details;
      if (response.statusCode == 400 || response.statusCode == 409) {
        final data = jsonDecode(utf8.decode(response.bodyBytes));
        details = data;
        if (data is Map<String, dynamic>) {
          for (final entry in data.entries) {
            switch (entry.value) {
              case final String message:
                errors[entry.key] = message;
              case final List messages
                  when messages.isNotEmpty && messages.first is String:
                errors[entry.key] = messages.first as String;
            }
          }
        }
      }
      throw _RequestFailed(response.statusCode, errors, details);
    }
    return response;
  }

  Future<void> _run(Future<void> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
      _fieldErrors = {};
    });
    try {
      await action();
    } on _RequestFailed catch (failure) {
      if (!mounted) return;
      if (failure.status == 401) {
        Navigator.of(context).pop('expired');
        return;
      }
      setState(() {
        _fieldErrors = failure.errors;
        _review.read(failure.details);
        if (failure.status == 400 ||
            failure.status == 403 ||
            failure.status == 409)
          _pendingWithdrawal = null;
        _error = switch (failure.status) {
          403 => 'Tu cuenta no tiene permiso para editar esta ficha.',
          404 => 'La alumna o el grupo seleccionado ya no está disponible.',
          400 => 'Revisa los campos indicados.',
          409 => failure.errors['detail'] ?? 'La ficha cambió desde que la abriste. Recárgala antes de guardar.',
          _ => 'No se pudo completar la operación.',
        };
        if (failure.status == 409 && _review.candidates.isEmpty)
          _needsReload = true;
        if (failure.status == 403) {
          _forbidden = true;
          _loaded = false;
        }
      });
    } on TimeoutException {
      if (mounted) {
        setState(
          () => _error = 'El servidor tardó demasiado. Si estabas guardando, vuelve a la lista y comprueba la ficha antes de reintentar.',
        );
      }
    } on http.ClientException {
      if (mounted) {
        setState(
          () => _error = 'No se pudo conectar al servidor. Si estabas guardando, vuelve a la lista y comprueba la ficha antes de reintentar.',
        );
      }
    } on FormatException {
      if (mounted) {
        setState(() => _error = 'La respuesta del servidor es inválida.');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _load() async {
    final response = await _request('GET');
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body
        case {
          'display_name': final String name,
          'group_id': final Object? groupId,
          'revision': final int revision,
          'groups': final List groups,
        }
        when (groupId == null || groupId is int) && revision >= 0) {
      final choices = <_Group>[
        for (final entry in groups)
          switch (entry) {
            {'id': final int id, 'name': final String name} => (
              id: id,
              name: name,
            ),
            _ => throw const FormatException(),
          },
      ];
      if (groupId != null && !choices.any((group) => group.id == groupId)) {
        throw const FormatException();
      }
      if (!mounted) return;
      final categoryName = body['category_name'];
      if (categoryName != null && categoryName is! String)
        throw const FormatException();
      final canAssign = body['can_assign_initial_category'] == true;
      final enrollment = body['current_enrollment'] ?? body['last_enrollment'];
      String? enrollmentStatus;
      String? enrollmentStartsAt;
      if (enrollment != null) {
        if (enrollment case {
          'status_name': final String status,
          'starts_at_display': final String since,
        }) {
          enrollmentStatus = status;
          enrollmentStartsAt = since;
        } else {
          throw const FormatException();
        }
      }
      final categories = canAssign
          ? parseStudentCategories(body['categories'])
          : <StudentCategoryChoice>[];
      setState(() {
        _name.text = name;
        _identity.load(body['profile']);
        _today = DateTime.tryParse(body['today'] as String? ?? '');
        _review.clear();
        _group = groupId as int?;
        _loadedGroup = _group;
        _groupReason.clear();
        _groups = choices;
        _revision = revision;
        _categoryName = categoryName as String?;
        _canAssignCategory = canAssign;
        _enrollmentStatus = enrollmentStatus;
        _enrollmentStartsAt = enrollmentStartsAt;
        _enrollmentEndsAt = enrollment is Map
            ? enrollment['ends_at_display'] as String?
            : null;
        _enrollmentId = enrollment is Map ? enrollment['id'] as String? : null;
        _isWithdrawn = body['is_withdrawn'] == true;
        _canWithdraw = body['can_withdraw_enrollment'] == true;
        _canReenroll = body['can_reenroll'] == true;
        _pendingWithdrawal = null;
        _categories = categories;
        _loaded = true;
        _needsReload = false;
      });
      return;
    }
    throw const FormatException();
  }

  Future<void> _confirmReload() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Recargar ficha'),
        content: const Text(
          'Se cargarán los datos actuales y se descartarán los cambios de este formulario.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Recargar'),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) await _run(_load);
  }

  Future<void> _assignInitialCategory() async {
    final revision = _revision;
    if (!_canEdit || !_canAssignCategory || revision == null) return;
    final category = await showDialog<String>(
      context: context,
      builder: (context) => SimpleDialog(
        title: const Text('Registrar categoría inicial'),
        children: [
          const Padding(
            padding: EdgeInsets.symmetric(horizontal: 24, vertical: 8),
            child: Text(
              'Selecciona el nivel confirmado para la alumna. Su grupo de clases se conserva.',
            ),
          ),
          for (final category in _categories)
            SimpleDialogOption(
              key: ValueKey('initial-category-${category.code}'),
              onPressed: () => Navigator.pop(context, category.code),
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Text(category.name),
              ),
            ),
          SimpleDialogOption(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancelar'),
          ),
        ],
      ),
    );
    if (category == null || !mounted) return;
    await _run(() async {
      final response = await _request(
        'POST',
        initialCategory: true,
        body: {'revision': revision, 'category': category},
      );
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data
          case {
            'id': final int id,
            'revision': final int nextRevision,
            'category': final String code,
            'category_name': final String name,
          }
          when id == widget.studentId &&
              code == category &&
              nextRevision == revision + 1) {
        if (!mounted) return;
        setState(() {
          _revision = nextRevision;
          _categoryName = name;
          _canAssignCategory = false;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Categoría inicial registrada.')),
        );
        return;
      }
      throw const FormatException();
    });
  }

  Future<void> _save() async {
    if (!_canEdit) return;
    if (!_form.currentState!.validate()) return;
    final group = _group;
    final revision = _revision;
    if (group == null || revision == null || _needsReload) return;
    await _run(() async {
      final response = await _request(
        'PATCH',
        body: {
          'display_name': _name.text.trim(),
          'group_id': group,
          'revision': revision,
          if (_group != _loadedGroup)
            'group_change_reason': _groupReason.text.trim(),
          ..._identity.payload,
          ..._review.payload,
        },
      );
      if (jsonDecode(response.body)
          case {'id': final int id, 'revision': final int savedRevision}
          when id == widget.studentId && savedRevision >= revision) {
        if (mounted) Navigator.of(context).pop('updated');
        return;
      }
      throw const FormatException();
    });
  }

  Future<void> _reenrollStudent() async {
    if (_busy || !_canReenroll) return;
    final result = await Navigator.push<String>(
      context,
      MaterialPageRoute(
        builder: (_) => StudentReentryPage(
          accessToken: widget.accessToken,
          studentId: widget.studentId,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.pop(context, 'expired');
      return;
    }
    if (result == 'reenrolled')
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Reingreso registrado.')));
    await _run(_load);
  }

  Future<void> _withdrawStudent() async {
    if (_busy ||
        _needsReload ||
        !_canWithdraw ||
        _revision == null ||
        _enrollmentId == null)
      return;
    if (_pendingWithdrawal == null) {
      final reason = await askStudentWithdrawal(context);
      if (reason == null || !mounted) return;
      _pendingWithdrawal = Map.unmodifiable({
        'request_id': newRequestId(),
        'revision': _revision!,
        'enrollment_id': _enrollmentId!,
        'reason': reason,
      });
    }
    final payload = _pendingWithdrawal!;
    await _run(() async {
      final response = await _request('POST', withdrawal: true, body: payload);
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (data
          case {
            'id': final int id,
            'status': 'finalizada',
            'enrollment_id': final String enrollmentId,
          }
          when id == widget.studentId &&
              enrollmentId == payload['enrollment_id']) {
        _pendingWithdrawal = null;
        if (!mounted) return;
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('Retiro registrado.')));
        await _load();
        return;
      }
      throw const FormatException();
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: AppBar(title: const Text('Editar ficha')),
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Card.outlined(
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (_busy)
                        const LinearProgressIndicator(
                          semanticsLabel: 'Procesando ficha',
                        ),
                      if (_error case final message?) ...[
                        const SizedBox(height: 16),
                        Semantics(
                          liveRegion: true,
                          child: Text(
                            message,
                            style: TextStyle(color: theme.colorScheme.error),
                          ),
                        ),
                      ],
                      if (!_loaded && !_busy && !_forbidden) ...[
                        const SizedBox(height: 16),
                        OutlinedButton(
                          onPressed: () => _run(_load),
                          child: const Text('Reintentar'),
                        ),
                      ],
                      if (_needsReload) ...[
                        const SizedBox(height: 16),
                        OutlinedButton.icon(
                          onPressed: _busy ? null : _confirmReload,
                          icon: const Icon(Icons.refresh),
                          label: const Text('Recargar ficha'),
                        ),
                      ],
                      if (_loaded) ...[
                        const SizedBox(height: 16),
                        Form(
                          key: _form,
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Text(
                                'Categoría: ${_categoryName ?? 'Sin categoría registrada'}',
                                key: const ValueKey('student-category'),
                                style: theme.textTheme.titleSmall,
                              ),
                              if (_canAssignCategory)
                                OutlinedButton.icon(
                                  key: const ValueKey(
                                    'assign-initial-category',
                                  ),
                                  onPressed: !_canEdit
                                      ? null
                                      : _assignInitialCategory,
                                  icon: const Icon(Icons.school_outlined),
                                  label: const Text(
                                    'Registrar categoría inicial',
                                  ),
                                ),
                              const SizedBox(height: 16),
                              Text(
                                'Matrícula: ${_enrollmentStatus ?? 'Sin matrícula registrada'}',
                                key: const ValueKey('student-enrollment'),
                                style: theme.textTheme.titleSmall,
                              ),
                              if (_enrollmentStartsAt != null)
                                Text(
                                  'Desde: $_enrollmentStartsAt',
                                  style: theme.textTheme.bodySmall,
                                ),
                              const SizedBox(height: 16),
                              if (_enrollmentEndsAt != null)
                                Text(
                                  'Hasta: $_enrollmentEndsAt',
                                  style: theme.textTheme.bodySmall,
                                ),
                              if (_isWithdrawn)
                                const Text(
                                  'Alumna retirada. Su ficha e historial se conservan.',
                                ),
                              if (_canWithdraw)
                                OutlinedButton.icon(
                                  key: const ValueKey('withdraw-student'),
                                  onPressed: _busy || _needsReload
                                      ? null
                                      : _withdrawStudent,
                                  style: OutlinedButton.styleFrom(
                                    foregroundColor: theme.colorScheme.error,
                                  ),
                                  icon: const Icon(Icons.person_off_outlined),
                                  label: Text(
                                    _pendingWithdrawal == null
                                        ? 'Retirar alumna'
                                        : 'Reintentar retiro pendiente',
                                  ),
                                ),
                              if (_canReenroll)
                                FilledButton.icon(
                                  key: const ValueKey('reenroll-student'),
                                  onPressed: _busy ? null : _reenrollStudent,
                                  icon: const Icon(
                                    Icons.person_add_alt_outlined,
                                  ),
                                  label: const Text('Registrar reingreso'),
                                ),
                              const SizedBox(height: 24),
                              TextFormField(
                                controller: _name,
                                enabled: _canEdit,
                                maxLength: 150,
                                textCapitalization: TextCapitalization.words,
                                decoration: InputDecoration(
                                  labelText: 'Nombre completo de la alumna',
                                  counterText: '',
                                  errorText: _fieldErrors['display_name'],
                                ),
                                validator: (value) =>
                                    value == null || value.trim().isEmpty
                                    ? 'Escribe el nombre completo.'
                                    : null,
                              ),
                              const SizedBox(height: 16),
                              StudentIdentityFields(
                                values: _identity,
                                enabled: _canEdit,
                                today: _today,
                                errors: _fieldErrors,
                              ),
                              const SizedBox(height: 16),
                              DuplicateReviewPanel(
                                review: _review,
                                enabled: _canEdit,
                              ),
                              const SizedBox(height: 16),
                              DropdownButtonFormField<int>(
                                key: ValueKey(_revision),
                                initialValue: _group,
                                isExpanded: true,
                                decoration: InputDecoration(
                                  labelText: 'Grupo',
                                  errorText: _fieldErrors['group_id'],
                                ),
                                items: [
                                  for (final group in _groups)
                                    DropdownMenuItem(
                                      value: group.id,
                                      child: Text(group.name),
                                    ),
                                ],
                                onChanged: !_canEdit
                                    ? null
                                    : (id) => setState(() {
                                        if (id != _group) _groupReason.clear();
                                        _group = id;
                                      }),
                                validator: (id) =>
                                    id == null ? 'Selecciona un grupo.' : null,
                              ),
                              if (_group != _loadedGroup) ...[
                                const SizedBox(height: 16),
                                TextFormField(
                                  key: const ValueKey(
                                    'student-group-change-reason',
                                  ),
                                  controller: _groupReason,
                                  enabled: _canEdit,
                                  minLines: 2,
                                  maxLines: 4,
                                  maxLength: 300,
                                  decoration: InputDecoration(
                                    labelText: 'Motivo del cambio de grupo',
                                    helperText: 'Explica por qué se realiza el traslado.',
                                    errorText:
                                        _fieldErrors['group_change_reason'],
                                  ),
                                  validator: (value) =>
                                      value == null || value.trim().isEmpty
                                      ? 'Explica el motivo del cambio de grupo.'
                                      : null,
                                ),
                              ],
                              const SizedBox(height: 16),
                              const Text(
                                'La apoderada y sus facultades se conservan al guardar. '
                                'El grupo determina qué docentes pueden consultar la ficha.',
                              ),
                              const SizedBox(height: 20),
                              FilledButton(
                                onPressed:
                                    !_canEdit ||
                                        _groups.isEmpty ||
                                        (_review.candidates.isNotEmpty &&
                                            !_review.canOverride)
                                    ? null
                                    : _save,
                                child: const Text('Guardar cambios'),
                              ),
                            ],
                          ),
                        ),
                      ],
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
}
