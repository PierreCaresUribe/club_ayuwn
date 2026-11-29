import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';

class StudentGroupPeriodsPage extends StatefulWidget {
  const StudentGroupPeriodsPage({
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
  State<StudentGroupPeriodsPage> createState() =>
      _StudentGroupPeriodsPageState();
}

class _StudentGroupPeriodsPageState extends State<StudentGroupPeriodsPage> {
  late final http.Client _client;
  List<Map<String, dynamic>> _rows = [];
  String? _name;
  String? _error;
  bool _busy = false;
  bool _loaded = false;
  bool _next = false;
  int _page = 1;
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

  Future<void> _load(int page) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _loaded = false;
      _rows = [];
      _error = null;
    });
    try {
      final request =
          http.Request(
              'GET',
              apiUri(
                '/api/alumnas/${widget.studentId}/periodos-grupo/?page=$page',
              ),
            )
            ..followRedirects = false
            ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
      final response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 10));
      if (!mounted) return;
      if (response.statusCode == 401) {
        Navigator.pop(context, true);
        return;
      }
      if (response.statusCode != 200) {
        setState(
          () => _error = response.statusCode == 403
              ? 'Tu cuenta no tiene permiso para consultar estos períodos.'
              : 'No se pudieron consultar los períodos.',
        );
        return;
      }
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is! Map ||
          body['student'] is! Map ||
          body['student']['id'] != widget.studentId ||
          body['student']['display_name'] is! String ||
          body['results'] is! List ||
          body['count'] is! int ||
          (body['next'] != null && body['next'] is! String))
        throw const FormatException();
      final rows = <Map<String, dynamic>>[];
      for (final row in body['results']) {
        if (row is! Map<String, dynamic> ||
            row['id'] is! int ||
            [
              'group_name',
              'starts_at_display',
              'origin',
              'origin_name',
              'opened_by_name',
              'start_reason',
              'end_reason',
            ].any((key) => row[key] is! String) ||
            (row['ends_at_display'] != null &&
                row['ends_at_display'] is! String) ||
            (row['closed_by_name'] != null && row['closed_by_name'] is! String))
          throw const FormatException();
        rows.add(row);
      }
      setState(() {
        _rows = rows;
        _name = body['student']['display_name'];
        _next = body['next'] != null;
        _page = page;
        _loaded = true;
      });
    } on TimeoutException {
      if (mounted)
        setState(
          () => _error = 'El servidor tardó demasiado. Intenta nuevamente.',
        );
    } on http.ClientException {
      if (mounted) setState(() => _error = 'No se pudo conectar al servidor.');
    } on FormatException {
      if (mounted)
        setState(() => _error = 'La respuesta del servidor es inválida.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: widget.embedded
        ? null
        : AppBar(title: const Text('Períodos en grupos')),
    body: SafeArea(
      child: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: ListView(
            padding: const EdgeInsets.all(20),
            children: [
              if (_name != null)
                Text(_name!, style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: 12),
              if (_busy) const LinearProgressIndicator(),
              if (_error != null)
                Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              Align(
                alignment: Alignment.centerRight,
                child: TextButton.icon(
                  onPressed: _busy ? null : () => _load(1),
                  icon: const Icon(Icons.refresh),
                  label: const Text('Actualizar'),
                ),
              ),
              if (_loaded && _rows.isEmpty)
                const Text(
                  'No hay períodos registrados desde la inicialización del prototipo.',
                ),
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
                        const SizedBox(height: 12),
                        Text('Desde: ${row['starts_at_display']}'),
                        Text(
                          row['ends_at_display'] == null
                              ? 'Vigente'
                              : 'Hasta: ${row['ends_at_display']}',
                        ),
                        const SizedBox(height: 12),
                        Text(
                          '${row['origin_name']} · ${row['opened_by_name']}',
                        ),
                        Text('Motivo de inicio: ${row['start_reason']}'),
                        if (row['ends_at_display'] != null) ...[
                          const SizedBox(height: 8),
                          Text(
                            'Cierre registrado por: ${row['closed_by_name']}',
                          ),
                          Text('Motivo de cierre: ${row['end_reason']}'),
                        ],
                        if (row['origin'] == 'initialization') ...[
                          const SizedBox(height: 12),
                          const Text(
                            'Fecha de inicialización del prototipo; no indica la fecha original de ingreso al grupo.',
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
