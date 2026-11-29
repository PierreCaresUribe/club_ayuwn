import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'appearance.dart';
import 'home_dashboard.dart';

class StudentPortalPage extends StatefulWidget {
  const StudentPortalPage({
    super.key,
    required this.accessToken,
    required this.onLogout,
    required this.onSessionExpired,
    this.clientFactory,
  });
  final String accessToken;
  final VoidCallback onLogout;
  final VoidCallback onSessionExpired;
  final http.Client Function()? clientFactory;

  @override
  State<StudentPortalPage> createState() => _StudentPortalPageState();
}

class _StudentPortalPageState extends State<StudentPortalPage>
    with WidgetsBindingObserver {
  static const sections = ['profile', 'schedule', 'evaluations', 'notices'];
  late final http.Client _client;
  int _selected = 0, _page = 1, _epoch = 0;
  bool _busy = true;
  String? _error;
  Map<String, dynamic>? _data;

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    WidgetsBinding.instance.addObserver(this);
    _load(0);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _client.close();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !_busy)
      _load(_selected, page: _page);
  }

  Future<void> _load(int section, {int page = 1}) async {
    final epoch = ++_epoch;
    setState(() {
      _selected = section;
      _page = page;
      _busy = true;
      _error = null;
      _data = null;
    });
    try {
      final request =
          http.Request(
              'GET',
              apiUri('/api/alumna/mi-informacion/').replace(
                queryParameters: {
                  'section': sections[section],
                  'page': '$page',
                },
              ),
            )
            ..followRedirects = false
            ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
      final response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 15));
      if (!mounted || epoch != _epoch) return;
      if (response.statusCode == 401 || response.statusCode == 403) {
        widget.onSessionExpired();
        return;
      }
      if (response.statusCode != 200) throw const FormatException();
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is! Map<String, dynamic> ||
          body['section'] != sections[section] ||
          body['student'] is! Map<String, dynamic> ||
          body['results'] is! List ||
          body['count'] is! int ||
          (body['student'] as Map)['display_name'] is! String ||
          !(body['results'] as List).every(
            (row) =>
                row is Map<String, dynamic> &&
                row['title'] is String &&
                row['detail'] is String,
          )) {
        throw const FormatException();
      }
      setState(() {
        _data = body;
        _busy = false;
      });
    } on TimeoutException {
      _failed(epoch, 'El servidor tardó demasiado. Vuelve a intentar.');
    } on http.ClientException {
      _failed(
        epoch,
        'No se pudo conectar. Revisa tu conexión y vuelve a intentar.',
      );
    } on FormatException {
      _failed(epoch, 'No se pudo consultar tu información. Vuelve a intentar.');
    }
  }

  void _failed(int epoch, String text) {
    if (mounted && epoch == _epoch)
      setState(() {
        _busy = false;
        _error = text;
        _data = null;
      });
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    return Scaffold(
      backgroundColor: Theme.of(context).colorScheme.surfaceContainerLowest,
      appBar: AppBar(
        title: const Text('Club Ayüwn'),
        actions: [
          if (isDesktopAppearance) const DesktopThemeToggle(),
          IconButton(
            tooltip: 'Actualizar',
            onPressed: _busy ? null : () => _load(_selected, page: _page),
            icon: const Icon(Icons.refresh),
          ),
          IconButton(
            tooltip: 'Cerrar sesión',
            onPressed: widget.onLogout,
            icon: const Icon(Icons.logout),
          ),
        ],
      ),
      body: _busy
          ? const Center(child: CircularProgressIndicator())
          : _error != null
          ? Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(_error!),
                    const SizedBox(height: 16),
                    FilledButton(
                      onPressed: () => _load(_selected, page: _page),
                      child: const Text('Reintentar'),
                    ),
                  ],
                ),
              ),
            )
          : data == null
          ? const SizedBox.shrink()
          : Align(
              alignment: Alignment.topCenter,
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 800),
                child: ListView(
                  padding: const EdgeInsets.all(20),
                  children: [
                    if (_selected == 0) ...[
                      HomeWelcome(
                        role: 'Alumna',
                        title: data['student']['display_name'] as String,
                        description: 'Tu espacio para seguir aprendiendo y creciendo en el club.',
                      ),
                      const SizedBox(height: 20),
                      Card.outlined(
                        child: Padding(
                          padding: const EdgeInsets.all(20),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'Grupo: ${data['student']['group_name'] ?? 'Sin grupo registrado'}',
                              ),
                              const SizedBox(height: 12),
                              Text(
                                'Categoría: ${data['student']['category_name'] ?? 'Sin categoría registrada'}',
                              ),
                            ],
                          ),
                        ),
                      ),
                      const SizedBox(height: 16),
                      Text(
                        'Tu actividad',
                        style: Theme.of(context).textTheme.titleLarge
                            ?.copyWith(fontWeight: FontWeight.w600),
                      ),
                      const SizedBox(height: 14),
                      HomeActionGrid(
                        actions: [
                          (
                            'Ver horarios',
                            'Tus próximas clases',
                            Icons.event_outlined,
                            () => _load(1),
                          ),
                          (
                            'Ver notas',
                            'Tu seguimiento deportivo',
                            Icons.assessment_outlined,
                            () => _load(2),
                          ),
                          (
                            'Ver avisos',
                            'Novedades del club',
                            Icons.campaign_outlined,
                            () => _load(3),
                          ),
                        ],
                      ),
                      const SizedBox(height: 20),
                      const Text(
                        'Para solicitar un cambio en tu ficha, contacta a Administración.',
                      ),
                    ] else ...[
                      Text(
                        data['student']['display_name'] as String,
                        style: Theme.of(context).textTheme.headlineSmall,
                      ),
                      const SizedBox(height: 16),
                      if ((data['period_note'] as String? ?? '').isNotEmpty)
                        Padding(
                          padding: const EdgeInsets.only(bottom: 16),
                          child: Text(data['period_note'] as String),
                        ),
                      if ((data['results'] as List).isEmpty)
                        const Text(
                          'No hay registros disponibles en esta sección.',
                        ),
                      for (final row in data['results'] as List)
                        Card.outlined(
                          margin: const EdgeInsets.only(bottom: 12),
                          child: Padding(
                            padding: const EdgeInsets.all(18),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                if (row['urgent'] == true)
                                  const Padding(
                                    padding: EdgeInsets.only(bottom: 8),
                                    child: Text(
                                      'Urgente',
                                      style: TextStyle(
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                  ),
                                Text(
                                  row['title'] as String,
                                  style: Theme.of(context)
                                      .textTheme
                                      .titleMedium,
                                ),
                                const SizedBox(height: 8),
                                Text(row['detail'] as String),
                                if (row['grade'] is String)
                                  Padding(
                                    padding: const EdgeInsets.only(top: 12),
                                    child: Chip(
                                      label: Text('Nota: ${row['grade']}'),
                                    ),
                                  ),
                                if (row['status'] is String)
                                  Padding(
                                    padding: const EdgeInsets.only(top: 12),
                                    child: Text(row['status'] as String),
                                  ),
                                if (row['body'] is String)
                                  Padding(
                                    padding: const EdgeInsets.only(top: 12),
                                    child: Text(row['body'] as String),
                                  ),
                              ],
                            ),
                          ),
                        ),
                      if (data['previous_page'] is int ||
                          data['next_page'] is int)
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            TextButton(
                              onPressed: data['previous_page'] is int
                                  ? () => _load(
                                      _selected,
                                      page: data['previous_page'] as int,
                                    )
                                  : null,
                              child: const Text('Anterior'),
                            ),
                            Text('Página $_page'),
                            TextButton(
                              onPressed: data['next_page'] is int
                                  ? () => _load(
                                      _selected,
                                      page: data['next_page'] as int,
                                    )
                                  : null,
                              child: const Text('Siguiente'),
                            ),
                          ],
                        ),
                    ],
                  ],
                ),
              ),
            ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _selected,
        onDestinationSelected: (index) => _load(index),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.person_outline),
            label: 'Mi ficha',
          ),
          NavigationDestination(
            icon: Icon(Icons.event_outlined),
            label: 'Horarios',
          ),
          NavigationDestination(
            icon: Icon(Icons.assessment_outlined),
            label: 'Notas',
          ),
          NavigationDestination(
            icon: Icon(Icons.campaign_outlined),
            label: 'Avisos',
          ),
        ],
      ),
    );
  }
}
