import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'api_config.dart';
import 'category_progress_page.dart';
import 'evaluations_page.dart';
import 'guardianship_page.dart';
import 'student_account_page.dart';
import 'student_edit_page.dart';
import 'student_group_periods_page.dart';
import 'student_history_page.dart';
import 'student_progress_page.dart';

/// Administrative actions and sports consultation share one pupil entry.
/// Every section is re-authorized online; hidden sections are not requested.
class StudentDetailPage extends StatefulWidget {
  const StudentDetailPage({
    super.key,
    required this.accessToken,
    required this.studentId,
    required this.canManage,
    this.clientFactory,
  });
  final String accessToken;
  final int studentId;
  final bool canManage;
  final http.Client Function()? clientFactory;
  @override
  State<StudentDetailPage> createState() => _StudentDetailPageState();
}

class _StudentDetailPageState extends State<StudentDetailPage> {
  late final http.Client _client;
  Map<String, dynamic>? _data;
  String? _error;
  int _section = 0, _sports = 0, _history = 0, _epoch = 0;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _load();
  }

  @override
  void dispose() {
    _epoch++;
    _client.close();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant StudentDetailPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.studentId != widget.studentId ||
        oldWidget.accessToken != widget.accessToken ||
        oldWidget.canManage != widget.canManage) {
      _section = 0;
      _sports = 0;
      _history = 0;
      _load();
    }
  }

  Future<void> _load() async {
    final epoch = ++_epoch;
    setState(() {
      _busy = true;
      _data = null;
      _error = null;
    });
    try {
      final request =
          http.Request('GET', apiUri('/api/alumnas/${widget.studentId}/'))
            ..followRedirects = false
            ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
      final response = await _client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(const Duration(seconds: 20));
      if (!mounted || epoch != _epoch) return;
      if (response.statusCode == 401) {
        Navigator.of(context).pop(true);
        return;
      }
      if (response.statusCode != 200) {
        setState(
          () => _error = response.statusCode == 403
              ? 'Tu cuenta no tiene permiso para consultar esta ficha.'
              : 'No se pudo consultar la ficha. Vuelve a intentar.',
        );
        return;
      }
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is! Map<String, dynamic> ||
          body['id'] != widget.studentId ||
          body['display_name'] is! String ||
          body['is_withdrawn'] is! bool ||
          [
            'group_name',
            'category_name',
          ].any((key) => body[key] != null && body[key] is! String) ||
          (body['profile'] != null && body['profile'] is! Map) ||
          (body['current_enrollment'] != null &&
              body['current_enrollment'] is! Map)) {
        throw const FormatException();
      }
      setState(() => _data = body);
    } on TimeoutException {
      if (mounted && epoch == _epoch)
        setState(() => _error = 'El servidor tardó demasiado en responder.');
    } on http.ClientException {
      if (mounted && epoch == _epoch)
        setState(() => _error = 'No se pudo conectar al servidor.');
    } on FormatException {
      if (mounted && epoch == _epoch)
        setState(() => _error = 'La respuesta del servidor es inválida.');
    } finally {
      if (mounted && epoch == _epoch) setState(() => _busy = false);
    }
  }

  Future<void> _edit() async {
    final result = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => StudentEditPage(
          studentId: widget.studentId,
          accessToken: widget.accessToken,
          clientFactory: widget.clientFactory,
        ),
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.of(context).pop(true);
      return;
    }
    await _load();
  }

  Future<void> _open(Widget page) async {
    final expired = await Navigator.of(context)
        .push<bool>(MaterialPageRoute(builder: (_) => page));
    if (!mounted) return;
    if (expired == true) {
      Navigator.of(context).pop(true);
      return;
    }
    await _load();
  }

  String _date(Object? raw) {
    final date = raw is String ? DateTime.tryParse(raw) : null;
    return date == null
        ? 'Sin registrar'
        : '${date.day.toString().padLeft(2, '0')}/${date.month.toString().padLeft(2, '0')}/${date.year}';
  }

  Widget _profile() {
    final data = _data!;
    final enrollment = data['current_enrollment'];
    final status = data['is_withdrawn'] == true
        ? 'Retirada'
        : enrollment is Map && enrollment['status_name'] is String
        ? enrollment['status_name'] as String
        : 'Sin matrícula vigente';
    final theme = Theme.of(context);
    return Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 720),
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Text(
              data['display_name'] as String,
              style: theme.textTheme.headlineSmall?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 16),
            Card.outlined(
              child: Padding(
                padding: const EdgeInsets.all(20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _info(
                      Icons.groups_outlined,
                      'Grupo',
                      data['group_name'] as String? ?? 'Sin grupo',
                    ),
                    const SizedBox(height: 16),
                    _info(
                      Icons.trending_up,
                      'Categoría deportiva',
                      data['category_name'] as String? ??
                          'Sin categoría registrada',
                    ),
                    const SizedBox(height: 16),
                    _info(Icons.fact_check_outlined, 'Matrícula', status),
                    if (widget.canManage && data['profile'] is Map) ...[
                      const SizedBox(height: 16),
                      _info(
                        Icons.cake_outlined,
                        'Fecha de nacimiento',
                        _date(data['profile']['birth_date']),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            if (widget.canManage) ...[
              const SizedBox(height: 20),
              FilledButton.icon(
                onPressed: _edit,
                icon: const Icon(Icons.edit_outlined),
                label: Text(
                  data['is_withdrawn'] == true
                      ? 'Gestionar reingreso'
                      : 'Editar ficha y matrícula',
                ),
              ),
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: data['is_withdrawn'] == true
                    ? null
                    : () => _open(
                        GuardianshipPage(
                          studentId: widget.studentId,
                          studentName: data['display_name'] as String,
                          accessToken: widget.accessToken,
                          clientFactory: widget.clientFactory,
                        ),
                      ),
                icon: const Icon(Icons.supervisor_account_outlined),
                label: const Text('Apoderados y facultades'),
              ),
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: () => _open(
                  StudentAccountPage(
                    accessToken: widget.accessToken,
                    studentId: widget.studentId,
                    clientFactory: widget.clientFactory,
                  ),
                ),
                icon: const Icon(Icons.person_pin_outlined),
                label: const Text('Acceso de la alumna a la app'),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _info(IconData icon, String label, String value) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Icon(icon, color: Theme.of(context).colorScheme.primary),
      const SizedBox(width: 12),
      Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: Theme.of(context).textTheme.labelLarge),
            const SizedBox(height: 2),
            Text(value, style: Theme.of(context).textTheme.bodyLarge),
          ],
        ),
      ),
    ],
  );

  Widget _segmented({
    required int selected,
    required List<String> labels,
    required ValueChanged<int> change,
  }) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
    child: SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: SegmentedButton<int>(
        showSelectedIcon: false,
        segments: [
          for (var i = 0; i < labels.length; i++)
            ButtonSegment(value: i, label: Text(labels[i])),
        ],
        selected: {selected},
        onSelectionChanged: (value) => change(value.single),
      ),
    ),
  );

  Widget _content() {
    if (_section == 0) return _profile();
    if (_section == 1)
      return Column(
        children: [
          _segmented(
            selected: _sports,
            labels: const ['Asistencia', 'Evaluaciones', 'Categoría'],
            change: (value) => setState(() => _sports = value),
          ),
          Expanded(
            child: KeyedSubtree(
              key: ValueKey('sports-$_sports'),
              child: switch (_sports) {
                0 => StudentProgressPage(
                  studentId: widget.studentId,
                  accessToken: widget.accessToken,
                  embedded: true,
                  clientFactory: widget.clientFactory,
                ),
                1 => EvaluationsPage(
                  studentId: widget.studentId,
                  accessToken: widget.accessToken,
                  embedded: true,
                  clientFactory: widget.clientFactory,
                ),
                _ => CategoryProgressPage(
                  studentId: widget.studentId,
                  accessToken: widget.accessToken,
                  embedded: true,
                  clientFactory: widget.clientFactory,
                ),
              },
            ),
          ),
        ],
      );
    // No construction or request of administrative history for other roles.
    if (!widget.canManage) return const SizedBox.shrink();
    return Column(
      children: [
        _segmented(
          selected: _history,
          labels: const ['Cambios', 'Grupos'],
          change: (value) => setState(() => _history = value),
        ),
        Expanded(
          child: KeyedSubtree(
            key: ValueKey('history-$_history'),
            child: _history == 0
                ? StudentHistoryPage(
                    studentId: widget.studentId,
                    accessToken: widget.accessToken,
                    embedded: true,
                    clientFactory: widget.clientFactory,
                  )
                : StudentGroupPeriodsPage(
                    studentId: widget.studentId,
                    accessToken: widget.accessToken,
                    embedded: true,
                    clientFactory: widget.clientFactory,
                  ),
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final labels = ['Ficha', 'Seguimiento', if (widget.canManage) 'Historial'];
    return Scaffold(
      backgroundColor: Theme.of(context).colorScheme.surfaceContainerLow,
      appBar: AppBar(
        title: const Text('Ficha de alumna'),
        actions: [
          IconButton(
            tooltip: 'Actualizar ficha',
            onPressed: _busy ? null : _load,
            icon: const Icon(Icons.refresh),
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: Column(
          children: [
            _segmented(
              selected: _section,
              labels: labels,
              change: (value) {
                setState(() => _section = value);
                _load();
              },
            ),
            if (_busy)
              const LinearProgressIndicator(
                semanticsLabel: 'Consultando ficha',
              ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.all(20),
                child: Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            if (_data != null && !_busy) Expanded(child: _content()),
          ],
        ),
      ),
    );
  }
}
