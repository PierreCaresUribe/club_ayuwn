import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'student_categories.dart';
import 'student_identity_fields.dart';
import 'student_edit_page.dart';
import 'activation_code_dialog.dart';

typedef _Choice = ({int id, String name});

class _RequestFailed implements Exception {
  const _RequestFailed(this.status, this.errors, [this.details]);
  final dynamic details;
  final int status;
  final Map<String, String> errors;
}

class StudentRegistrationPage extends StatefulWidget {
  const StudentRegistrationPage({
    super.key,
    required this.accessToken,
    this.initialGroupId,
    this.clientFactory,
  });

  final String accessToken;
  final int? initialGroupId;
  final http.Client Function()? clientFactory;

  @override
  State<StudentRegistrationPage> createState() =>
      _StudentRegistrationPageState();
}

class _StudentRegistrationPageState extends State<StudentRegistrationPage> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _guardianSearch = TextEditingController();
  final _identity = StudentIdentityControllers();
  final _review = DuplicateReviewState();
  DateTime? _today;
  late final http.Client _client;
  late final String _requestId;
  bool _busy = false;
  bool _loaded = false;
  String? _error;
  Map<String, String> _fieldErrors = {};
  int? _group;
  int? _guardian;
  String? _category;
  List<StudentCategoryChoice> _categories = [];
  List<_Choice> _groups = [];
  List<_Choice> _guardians = [];

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    final random = Random.secure();
    final bytes = List.generate(16, (_) => random.nextInt(256));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    _requestId = bytes
        .map((byte) => byte.toRadixString(16).padLeft(2, '0'))
        .join();
    _guardianSearch.addListener(_onGuardianSearch);
    for (final controller in [_name, ..._identity.all]) {
      controller.addListener(_clearReview);
    }
    _run(_loadOptions);
  }

  @override
  void dispose() {
    for (final controller in [_name, ..._identity.all]) {
      controller.removeListener(_clearReview);
    }
    _identity.dispose();
    _review.reason.dispose();
    _name.dispose();
    _guardianSearch.removeListener(_onGuardianSearch);
    _guardianSearch.dispose();
    _client.close();
    super.dispose();
  }

  void _onGuardianSearch() {
    if (_guardian != null &&
        !_guardians.any(
          (person) =>
              person.id == _guardian && person.name == _guardianSearch.text,
        )) {
      setState(() => _guardian = null);
    }
  }

  void _clearReview() {
    if (_loaded && !_busy && _review.candidates.isNotEmpty)
      setState(_review.clear);
  }

  Future<void> _openExisting(int id) async {
    final result = await Navigator.push<String>(
      context,
      MaterialPageRoute(
        builder: (_) => StudentEditPage(
          accessToken: widget.accessToken,
          studentId: id,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (mounted)
      Navigator.pop(context, result == 'expired' ? 'expired' : 'existing');
  }

  Future<http.Response> _request(
    String method, {
    Map<String, Object>? body,
  }) async {
    final request = http.Request(method, apiUri('/api/alumnas/registro/'))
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
        _error = switch (failure.status) {
          403 => 'Tu cuenta no tiene permiso para registrar alumnas.',
          400 => 'Revisa los campos indicados.',
          409 =>
            failure.errors['detail'] ??
                'Revisa la lista antes de repetir el registro.',
          _ => 'No se pudo completar el registro.',
        };
        if (failure.status == 403) _loaded = false;
      });
    } on TimeoutException {
      if (mounted)
        setState(
          () => _error =
              'El servidor tardó demasiado. Puedes reintentar este envío.',
        );
    } on http.ClientException {
      if (mounted)
        setState(
          () => _error =
              'No se pudo conectar al servidor. Puedes reintentar este envío.',
        );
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

  Future<void> _loadOptions() async {
    final response = await _request('GET');
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body case {
      'groups': final List groups,
      'guardians': final List guardians,
      'categories': final List categories,
    }) {
      final groupChoices = _choices(groups);
      final guardianChoices = _choices(guardians);
      final categoryChoices = parseStudentCategories(categories);
      if (!mounted) return;
      setState(() {
        _groups = groupChoices;
        _guardians = guardianChoices;
        _categories = categoryChoices;
        _today = DateTime.tryParse(body['today'] as String? ?? '');
        _group = _groups.any((group) => group.id == widget.initialGroupId)
            ? widget.initialGroupId
            : null;
        _loaded = true;
      });
      return;
    }
    throw const FormatException();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final group = _group;
    final guardian = _guardian;
    final category = _category;
    if (group == null || guardian == null || category == null) {
      setState(
        () => _error =
            'Selecciona categoría, grupo y apoderado principal de las listas.',
      );
      return;
    }
    await _run(() async {
      final response = await _request(
        'POST',
        body: {
          'request_id': _requestId,
          'identity_verified': true,
          'display_name': _name.text.trim(),
          'group_id': group,
          'guardian_id': guardian,
          'category': category,
          ..._identity.payload,
          ..._review.payload,
        },
      );
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body case {'id': final int id} when id > 0) {
        final account = body['account'];
        if (account is Map<String, dynamic> &&
            account['username'] is String &&
            account['role'] == 'student') {
          final activation = ActivationCodeData.read(account['activation']);
          if (response.statusCode == 201 && activation == null)
            throw const FormatException();
          if (activation != null && mounted) {
            await showActivationCodeDialog(
              context,
              username: account['username'] as String,
              activation: activation,
            );
          } else if (mounted) {
            await showDialog<void>(
              context: context,
              builder: (dialogContext) => AlertDialog(
                title: const Text('Alumna y cuenta ya registradas'),
                content: Text(
                  'Usuario: ${account['username']}\nPuedes emitir un nuevo código desde Cuentas y acceso si necesitas entregarlo otra vez.',
                ),
                actions: [
                  TextButton(
                    onPressed: () => Navigator.pop(dialogContext),
                    child: const Text('Continuar'),
                  ),
                ],
              ),
            );
          }
        } else if (response.statusCode == 201) {
          throw const FormatException();
        }
        if (mounted) Navigator.of(context).pop('created');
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
      appBar: AppBar(title: const Text('Registrar alumna')),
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
                          semanticsLabel: 'Procesando registro',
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
                      if (!_loaded && !_busy) ...[
                        const SizedBox(height: 16),
                        OutlinedButton(
                          onPressed: () => _run(_loadOptions),
                          child: const Text('Reintentar'),
                        ),
                      ],
                      if (_loaded) ...[
                        const SizedBox(height: 16),
                        Form(
                          key: _form,
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              TextFormField(
                                controller: _name,
                                enabled: !_busy,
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
                                includeAddress: false,
                                enabled: !_busy,
                                today: _today,
                                errors: _fieldErrors,
                              ),
                              const SizedBox(height: 16),
                              DuplicateReviewPanel(
                                review: _review,
                                enabled: !_busy,
                                onOpen: _openExisting,
                              ),
                              const SizedBox(height: 16),
                              DropdownButtonFormField<String>(
                                key: const ValueKey('registration-category'),
                                initialValue: _category,
                                isExpanded: true,
                                decoration: InputDecoration(
                                  labelText: 'Categoría deportiva inicial',
                                  helperText:
                                      'Es independiente del grupo de clases.',
                                  errorText: _fieldErrors['category'],
                                ),
                                items: [
                                  for (final category in _categories)
                                    DropdownMenuItem(
                                      value: category.code,
                                      child: Text(category.name),
                                    ),
                                ],
                                onChanged: _busy
                                    ? null
                                    : (value) =>
                                          setState(() => _category = value),
                                validator: (value) => value == null
                                    ? 'Selecciona una categoría.'
                                    : null,
                              ),
                              const SizedBox(height: 16),
                              DropdownButtonFormField<int>(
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
                                onChanged: _busy
                                    ? null
                                    : (id) => setState(() => _group = id),
                                validator: (id) =>
                                    id == null ? 'Selecciona un grupo.' : null,
                              ),
                              if (_groups.isEmpty)
                                const Text(
                                  'Primero debe existir un grupo de entrenamiento.',
                                ),
                              const SizedBox(height: 16),
                              DropdownMenu<int>(
                                key: const ValueKey('registration-guardian'),
                                controller: _guardianSearch,
                                expandedInsets: EdgeInsets.zero,
                                enabled: !_busy && _guardians.isNotEmpty,
                                enableFilter: true,
                                requestFocusOnTap: true,
                                menuHeight: 240,
                                label: const Text('Apoderado principal'),
                                errorText: _fieldErrors['guardian_id'],
                                dropdownMenuEntries: [
                                  for (final guardian in _guardians)
                                    DropdownMenuEntry(
                                      value: guardian.id,
                                      label: guardian.name,
                                    ),
                                ],
                                onSelected: (id) =>
                                    setState(() => _guardian = id),
                              ),
                              if (_guardians.isEmpty)
                                const Text(
                                  'Primero debe existir una cuenta activa de apoderado.',
                                ),
                              const SizedBox(height: 16),
                              StudentAddressFields(
                                values: _identity,
                                enabled: !_busy,
                                guardianSelected: _guardian != null,
                                errors: _fieldErrors,
                              ),
                              const SizedBox(height: 16),
                              const Text(
                                'El apoderado principal podrá consultar la ficha. '
                                'Las facultades de ausencia y pago se gestionan desde la tutela.',
                              ),
                              const SizedBox(height: 20),
                              const Text(
                                'Se creará también su cuenta de acceso. Verifica la identidad antes de registrar y entregar el código.',
                              ),
                              const SizedBox(height: 16),
                              FilledButton(
                                onPressed:
                                    _busy ||
                                        _groups.isEmpty ||
                                        _guardians.isEmpty ||
                                        (_review.candidates.isNotEmpty &&
                                            !_review.canOverride)
                                    ? null
                                    : _save,
                                child: const Text('Registrar alumna'),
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
