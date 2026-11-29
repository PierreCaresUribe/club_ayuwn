import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';

class GuardianshipPage extends StatefulWidget {
  const GuardianshipPage({
    super.key,
    required this.studentId,
    required this.studentName,
    required this.accessToken,
    this.clientFactory,
  });

  final int studentId;
  final String studentName;
  final String accessToken;
  final http.Client Function()? clientFactory;

  @override
  State<GuardianshipPage> createState() => _GuardianshipPageState();
}

class _RequestFailed implements Exception {
  const _RequestFailed(this.status);
  final int status;
}

class _GuardianshipPageState extends State<GuardianshipPage> {
  static const _labels = {
    'can_view': 'Consultar ficha',
    'can_justify_absence': 'Avisar ausencias',
    'can_pay': 'Realizar pagos',
  };

  late final http.Client _client;
  bool _busy = false;
  bool _loaded = false;
  String? _error;
  int? _linkId;
  String? _guardianName;
  int? _selectedGuardian;
  List<({int id, String name})> _guardians = [];
  Map<String, bool> _grants = {};

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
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
    Map<String, Object>? body,
  }) async {
    final request = http.Request(method, apiUri('$path'))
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
        if (failure.status == 403 || failure.status == 409) _loaded = false;
        _error = switch (failure.status) {
          403 => 'Tu cuenta no tiene permiso para gestionar tutelas.',
          409 =>
            'La tutela cambió. Actualiza la información y vuelve a intentar.',
          _ => 'No se pudo completar la solicitud.',
        };
      });
    } on TimeoutException {
      if (mounted)
        setState(() => _error = 'Django tardó demasiado en responder.');
    } on http.ClientException {
      if (mounted) setState(() => _error = 'No se pudo conectar a Django.');
    } on FormatException {
      if (mounted)
        setState(() => _error = 'Django devolvió una respuesta inválida.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _load() async {
    final response = await _request(
      'GET',
      '/api/alumnas/${widget.studentId}/tutela-principal/',
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body case {
      'guardianship': final link,
      'guardians': final List people,
    }) {
      final guardians = [
        for (final person in people)
          switch (person) {
            {'id': final int id, 'name': final String name} => (
              id: id,
              name: name,
            ),
            _ => throw const FormatException(),
          },
      ];
      if (link != null && link is! Map<String, dynamic>) {
        throw const FormatException();
      }
      final record = link as Map<String, dynamic>?;
      final id = record?['id'];
      final name = record?['guardian_name'];
      if (record != null &&
          (id is! int ||
              name is! String ||
              _labels.keys.any((key) => record[key] is! bool))) {
        throw const FormatException();
      }
      if (!mounted) return;
      setState(() {
        _linkId = id as int?;
        _guardianName = name as String?;
        _selectedGuardian = null;
        _guardians = guardians;
        _grants = {for (final key in _labels.keys) key: record?[key] == true};
        _loaded = true;
      });
      return;
    }
    throw const FormatException();
  }

  Future<void> _save() async {
    final link = _linkId;
    final guardian = _selectedGuardian;
    if (link == null && guardian == null) return;
    await _run(() async {
      if (link == null) {
        await _request(
          'POST',
          '/api/tutelas/',
          body: {
            'student_id': widget.studentId,
            'guardian_id': guardian!,
            ..._grants,
          },
        );
      } else {
        await _request('PATCH', '/api/tutelas/$link/', body: _grants);
      }
      await _refreshAfterSave(
        link == null ? 'Tutela asignada.' : 'Facultades guardadas.',
      );
    });
  }

  Future<void> _replaceGuardian() async {
    final link = _linkId;
    final guardian = _selectedGuardian;
    if (link == null || guardian == null) return;
    final name = _guardians.firstWhere((person) => person.id == guardian).name;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('¿Cambiar apoderado principal?'),
        content: Text(
          '$name reemplazará a $_guardianName. El nuevo vínculo empezará con '
          'sus facultades desactivadas. Podrás habilitarlas después.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Cambiar apoderado'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
    await _run(() async {
      await _request(
        'POST',
        '/api/alumnas/${widget.studentId}/tutela-principal/',
        body: {'guardian_id': guardian, 'current_guardianship_id': link},
      );
      await _refreshAfterSave('Apoderado principal actualizado.');
    });
  }

  Future<void> _refreshAfterSave(String message) async {
    if (!mounted) return;
    setState(() => _loaded = false);
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final hasLink = _linkId != null;
    final canAssign = _guardians.isNotEmpty;

    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: AppBar(title: const Text('Tutela principal')),
      body: SafeArea(
        child: Center(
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
                      Text(
                        widget.studentName,
                        style: theme.textTheme.headlineSmall,
                      ),
                      if (_busy) ...[
                        const SizedBox(height: 16),
                        const LinearProgressIndicator(
                          semanticsLabel: 'Procesando solicitud',
                        ),
                      ],
                      if (_error case final message?) ...[
                        const SizedBox(height: 16),
                        Text(
                          message,
                          style: TextStyle(color: theme.colorScheme.error),
                        ),
                      ],
                      if (!_loaded && !_busy) ...[
                        const SizedBox(height: 16),
                        OutlinedButton(
                          onPressed: () => _run(_load),
                          child: const Text('Actualizar'),
                        ),
                      ],
                      if (_loaded) ...[
                        const SizedBox(height: 16),
                        if (hasLink)
                          Text('Apoderado: $_guardianName')
                        else if (canAssign)
                          DropdownButtonFormField<int>(
                            isExpanded: true,
                            initialValue: _selectedGuardian,
                            decoration: const InputDecoration(
                              labelText: 'Apoderado',
                            ),
                            items: [
                              for (final guardian in _guardians)
                                DropdownMenuItem(
                                  value: guardian.id,
                                  child: Text(guardian.name),
                                ),
                            ],
                            onChanged: _busy
                                ? null
                                : (id) =>
                                      setState(() => _selectedGuardian = id),
                          )
                        else
                          const Text(
                            'No hay cuentas activas de apoderados para asignar.',
                          ),
                        if (hasLink || canAssign) ...[
                          const SizedBox(height: 12),
                          for (final permission in _labels.entries)
                            SwitchListTile(
                              contentPadding: EdgeInsets.zero,
                              title: Text(permission.value),
                              value: _grants[permission.key] ?? false,
                              onChanged: _busy
                                  ? null
                                  : (value) => setState(
                                      () => _grants[permission.key] = value,
                                    ),
                            ),
                          const SizedBox(height: 16),
                          FilledButton(
                            onPressed:
                                _busy || (!hasLink && _selectedGuardian == null)
                                ? null
                                : _save,
                            child: Text(
                              hasLink ? 'Guardar facultades' : 'Asignar tutela',
                            ),
                          ),
                        ],
                        if (hasLink && canAssign) ...[
                          const SizedBox(height: 24),
                          DropdownButtonFormField<int>(
                            key: ValueKey(_linkId),
                            isExpanded: true,
                            initialValue: _selectedGuardian,
                            decoration: const InputDecoration(
                              labelText: 'Nuevo apoderado principal',
                            ),
                            items: [
                              for (final guardian in _guardians)
                                DropdownMenuItem(
                                  value: guardian.id,
                                  child: Text(guardian.name),
                                ),
                            ],
                            onChanged: _busy
                                ? null
                                : (id) =>
                                      setState(() => _selectedGuardian = id),
                          ),
                          const SizedBox(height: 12),
                          OutlinedButton(
                            onPressed: _busy || _selectedGuardian == null
                                ? null
                                : _replaceGuardian,
                            child: const Text('Cambiar apoderado'),
                          ),
                        ],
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
