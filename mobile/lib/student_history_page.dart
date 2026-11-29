import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';

typedef _Change = ({
  String field,
  String? before,
  String? after,
  String? reason,
});
typedef _Event = ({
  int id,
  String createdAtDisplay,
  String actorName,
  String actorUsername,
  List<_Change> changes,
});

class _RequestFailed implements Exception {
  const _RequestFailed(this.status);
  final int status;
}

class StudentHistoryPage extends StatefulWidget {
  const StudentHistoryPage({
    super.key,
    required this.accessToken,
    required this.studentId,
    this.embedded = false,
    this.clientFactory,
  });

  final String accessToken;
  final int studentId;
  final bool embedded;
  final http.Client Function()? clientFactory;

  @override
  State<StudentHistoryPage> createState() => _StudentHistoryPageState();
}

class _StudentHistoryPageState extends State<StudentHistoryPage> {
  late final http.Client _client;
  List<_Event> _events = [];
  String? _studentName;
  String? _timeZoneLabel;
  String? _error;
  int _page = 1;
  int _total = 0;
  bool _hasNext = false;
  bool _busy = false;
  bool _loaded = false;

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

  List<_Change> _changes(List<dynamic> entries) => [
    for (final entry in entries)
      switch (entry) {
        {
          'field': final String field,
          'before': final Object? before,
          'after': final Object? after,
        }
            when (field == 'display_name' ||
                    field == 'group' ||
                    field == 'category' ||
                    field == 'enrollment' ||
                    field == 'confirmation' ||
                    field == 'profile') &&
                (before == null || before is String) &&
                (after == null || after is String) =>
          (
            field: field,
            before: before as String?,
            after: after as String?,
            reason: entry['reason'] as String?,
          ),
        _ => throw const FormatException(),
      },
  ];

  _Event _event(dynamic value) {
    if (value case {
      'id': final int id,
      'created_at': final String createdAt,
      'created_at_display': final String createdAtDisplay,
      'actor_name': final String actorName,
      'actor_username': final String actorUsername,
      'changes': final List changes,
    }) {
      final date = DateTime.tryParse(createdAt);
      if (date == null) throw const FormatException();
      return (
        id: id,
        createdAtDisplay: createdAtDisplay,
        actorName: actorName,
        actorUsername: actorUsername,
        changes: _changes(changes),
      );
    }
    throw const FormatException();
  }

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final request =
          http.Request(
              'GET',
              apiUri('/api/alumnas/${widget.studentId}/historial/?page=$page'),
            )
            ..followRedirects = false
            ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
      final response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 10));
      if (response.statusCode != 200) {
        throw _RequestFailed(response.statusCode);
      }
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body
          case {
            'student': {'id': final int id, 'display_name': final String name},
            'count': final int count,
            'next': final Object? next,
            'results': final List results,
            'time_zone_label': final String timeZoneLabel,
          }
          when id == widget.studentId &&
              count >= 0 &&
              (next == null || next is String)) {
        final events = [for (final entry in results) _event(entry)];
        if (!mounted) return;
        setState(() {
          _studentName = name;
          _timeZoneLabel = timeZoneLabel;
          _events = events;
          _total = count;
          _page = page;
          _hasNext = next != null;
          _loaded = true;
        });
      } else {
        throw const FormatException();
      }
    } on _RequestFailed catch (failure) {
      if (!mounted) return;
      if (failure.status == 401) {
        Navigator.of(context).pop(true);
        return;
      }
      setState(() {
        _error = switch (failure.status) {
          403 => 'Tu cuenta no tiene permiso para consultar este historial.',
          404 => 'La ficha o la página solicitada no está disponible.',
          _ => 'No se pudo consultar el historial.',
        };
        if (failure.status == 403 || failure.status == 404) {
          _loaded = false;
          _studentName = null;
          _events = [];
        }
      });
    } on TimeoutException {
      if (mounted) {
        setState(() => _error = 'El servidor tardó demasiado en responder.');
      }
    } on http.ClientException {
      if (mounted) {
        setState(() => _error = 'No se pudo conectar al servidor.');
      }
    } on FormatException {
      if (mounted) {
        setState(() => _error = 'La respuesta del servidor es inválida.');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _value(_Change change, String? value) =>
      value ?? (change.field == 'group' ? 'Sin grupo' : 'Sin dato');

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: widget.embedded
          ? null
          : AppBar(title: const Text('Historial de cambios')),
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_studentName case final name?) ...[
                    Text(name, style: theme.textTheme.titleLarge),
                    const SizedBox(height: 8),
                  ],
                  const Text(
                    'Cambios de ficha y matrícula, del más reciente al más antiguo.',
                  ),
                  if (_loaded && _timeZoneLabel != null) ...[
                    const SizedBox(height: 8),
                    Text('Horario del club: $_timeZoneLabel'),
                  ],
                  const SizedBox(height: 16),
                  if (_busy)
                    const LinearProgressIndicator(
                      semanticsLabel: 'Consultando historial',
                    ),
                  if (_error case final message?)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 16),
                      child: Semantics(
                        liveRegion: true,
                        child: Text(
                          message,
                          style: TextStyle(color: theme.colorScheme.error),
                        ),
                      ),
                    ),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton.icon(
                      onPressed: _busy ? null : () => _load(1),
                      icon: const Icon(Icons.refresh),
                      label: const Text('Actualizar'),
                    ),
                  ),
                  if (_loaded) ...[
                    if (_events.isEmpty)
                      const Text(
                        'Aún no hay cambios de nombre, grupo o categoría registrados.',
                      )
                    else ...[
                      Text('$_total cambios registrados'),
                      const SizedBox(height: 12),
                    ],
                    for (final event in _events)
                      Card.outlined(
                        key: ValueKey(event.id),
                        margin: const EdgeInsets.only(bottom: 12),
                        child: Padding(
                          padding: const EdgeInsets.all(20),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Text(
                                event.createdAtDisplay,
                                style: theme.textTheme.titleSmall,
                              ),
                              const SizedBox(height: 6),
                              Text(
                                'Por ${event.actorName} (${event.actorUsername})',
                              ),
                              for (final change in event.changes) ...[
                                const Divider(height: 24),
                                Text(switch (change.field) {
                                  'display_name' => 'Nombre completo',
                                  'profile' => 'Datos de ficha',
                                  'category' => 'Categoría deportiva',
                                  'enrollment' => 'Matrícula',
                                  'confirmation' =>
                                    'Confirmación docente externa',
                                  _ => 'Grupo',
                                }, style: theme.textTheme.titleSmall),
                                const SizedBox(height: 6),
                                Text(
                                  'Antes: ${_value(change, change.before)}',
                                  style: TextStyle(
                                    color: theme.colorScheme.onSurfaceVariant,
                                  ),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  'Después: ${_value(change, change.after)}',
                                ),
                                if (change.reason != null)
                                  Text('Motivo: ${change.reason}'),
                              ],
                            ],
                          ),
                        ),
                      ),
                    if (_page > 1 || _hasNext)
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
                            onPressed: _busy || !_hasNext
                                ? null
                                : () => _load(_page + 1),
                            icon: const Icon(Icons.chevron_right),
                          ),
                        ],
                      ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
