import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

typedef _Group = ({int id, String name});

class _RequestFailed implements Exception {
  const _RequestFailed(this.status, this.errors);
  final int status;
  final Map<String, String> errors;
}

class StudentEditPage extends StatefulWidget {
  const StudentEditPage({
    super.key,
    required this.accessToken,
    required this.studentId,
  });

  final String accessToken;
  final int studentId;

  @override
  State<StudentEditPage> createState() => _StudentEditPageState();
}

class _StudentEditPageState extends State<StudentEditPage> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _client = http.Client();
  List<_Group> _groups = [];
  int? _group;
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
    _run(_load);
  }

  @override
  void dispose() {
    _name.dispose();
    _client.close();
    super.dispose();
  }

  Future<http.Response> _request(
    String method, {
    Map<String, Object>? body,
  }) async {
    final request =
        http.Request(
            method,
            Uri.parse('http://10.0.2.2:8000/api/alumnas/${widget.studentId}/'),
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
      if (response.statusCode == 400 || response.statusCode == 409) {
        final data = jsonDecode(utf8.decode(response.bodyBytes));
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
      throw _RequestFailed(response.statusCode, errors);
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
        _error = switch (failure.status) {
          403 => 'Tu cuenta no tiene permiso para editar esta ficha.',
          404 => 'La alumna o el grupo seleccionado ya no está disponible.',
          400 => 'Revisa los campos indicados.',
          409 => failure.errors['detail'] ?? 'La ficha cambió desde que la abriste. Recárgala antes de guardar.',
          _ => 'No se pudo completar la operación.',
        };
        if (failure.status == 409) _needsReload = true;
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
      setState(() {
        _name.text = name;
        _group = groupId as int?;
        _groups = choices;
        _revision = revision;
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

  Future<void> _save() async {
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
                              TextFormField(
                                controller: _name,
                                enabled: !_busy && !_needsReload,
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
                                onChanged: _busy || _needsReload
                                    ? null
                                    : (id) => setState(() => _group = id),
                                validator: (id) =>
                                    id == null ? 'Selecciona un grupo.' : null,
                              ),
                              const SizedBox(height: 16),
                              const Text(
                                'La apoderada y sus facultades se conservan al guardar. '
                                'El grupo determina qué docentes pueden consultar la ficha.',
                              ),
                              const SizedBox(height: 20),
                              FilledButton(
                                onPressed:
                                    _busy || _needsReload || _groups.isEmpty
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
