import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'guardianship_page.dart';
import 'student_edit_page.dart';
import 'student_history_page.dart';
import 'student_group_periods_page.dart';
import 'student_registration_page.dart';
import 'api_config.dart';
import 'evaluations_page.dart';
import 'category_progress_page.dart';
import 'student_progress_page.dart';
import 'student_account_page.dart';

typedef _Student = ({
  int id,
  String name,
  String? groupName,
  String? categoryName,
  bool isWithdrawn,
});

class _RequestFailed implements Exception {
  const _RequestFailed(this.status, this.message);
  final int status;
  final String message;
}

class StudentsPage extends StatefulWidget {
  const StudentsPage({
    super.key,
    required this.accessToken,
    required this.canManageGuardianships,
  });
  final bool canManageGuardianships;
  final String accessToken;

  @override
  State<StudentsPage> createState() => _StudentsPageState();
}

class _StudentsPageState extends State<StudentsPage> {
  final _client = http.Client();
  final _search = TextEditingController();
  Timer? _searchDebounce;
  int? _group;
  List<({int id, String name})> _groups = [];
  int _page = 1;
  int _total = 0;
  bool _hasNext = false;
  bool _reloadQueued = false;
  bool _busy = false;
  bool _loaded = false;
  String? _error;
  List<_Student> _students = [];

  @override
  void initState() {
    super.initState();
    _run(_load);
  }

  @override
  void dispose() {
    _searchDebounce?.cancel();
    _search.dispose();
    _client.close();
    super.dispose();
  }

  void _reload({int page = 1}) {
    _searchDebounce?.cancel();
    if (!mounted) return;
    setState(() {
      _page = page;
      _loaded = false;
    });
    if (_busy) {
      _reloadQueued = true;
      return;
    }
    _run(_load);
  }

  void _onSearchChanged(String value) {
    _searchDebounce?.cancel();
    setState(() {
      _page = 1;
      _loaded = false;
    });
    _searchDebounce = Timer(const Duration(milliseconds: 400), _reload);
  }

  Future<http.Response> _request(String path) async {
    final request = http.Request('GET', apiUri('$path'))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer ${widget.accessToken}';
    final response = await _client
        .send(request)
        .then(http.Response.fromStream)
        .timeout(const Duration(seconds: 10));
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw _RequestFailed(
        response.statusCode,
        response.statusCode == 403
            ? 'Tu cuenta no tiene permiso para consultar estas alumnas.'
            : 'No se pudo consultar la lista de alumnas.',
      );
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
        _reloadQueued = false;
        Navigator.of(context).pop(true);
        return;
      }
      setState(() {
        if (failure.status == 403) {
          _loaded = false;
          _group = null;
          _groups = [];
        }
        _error = failure.message;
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
      if (mounted) {
        setState(() => _busy = false);
        if (_reloadQueued) {
          _reloadQueued = false;
          _run(_load);
        }
      }
    }
  }

  Future<void> _load() async {
    _reloadQueued = false;
    final group = _group;
    final term = _search.text.trim();
    final page = _page;
    final path = Uri(
      path: '/api/alumnas/',
      queryParameters: {
        'search': term,
        'page': '$page',
        if (group != null) 'group_id': '$group',
      },
    ).toString();
    final response = await _request(path);
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body is! Map<String, dynamic> ||
        body['results'] is! List ||
        body['groups'] is! List ||
        body['count'] is! int ||
        (body['count'] as int) < 0 ||
        (body['next'] != null && body['next'] is! String)) {
      throw const FormatException();
    }
    final students = <_Student>[
      for (final entry in body['results'] as List)
        switch (entry) {
          {
            'id': final int id,
            'display_name': final String name,
            'group_name': final Object? groupName,
          }
              when groupName == null || groupName is String =>
            (
              id: id,
              name: name,
              groupName: groupName as String?,
              categoryName: switch (entry['category_name']) {
                null => null,
                final String name => name,
                _ => throw const FormatException(),
              },
              isWithdrawn: entry['is_withdrawn'] == true,
            ),
          _ => throw const FormatException(),
        },
    ];
    final groups = <({int id, String name})>[
      for (final entry in body['groups'] as List)
        switch (entry) {
          {'id': final int id, 'name': final String name} => (
            id: id,
            name: name,
          ),
          _ => throw const FormatException(),
        },
    ];
    if (!mounted ||
        group != _group ||
        term != _search.text.trim() ||
        page != _page)
      return;
    setState(() {
      _total = body['count'] as int;
      _hasNext = body['next'] != null;
      _students = students;
      _groups = groups;
      _loaded = true;
    });
  }

  Future<void> _registerStudent() async {
    final result = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (context) => StudentRegistrationPage(
          accessToken: widget.accessToken,
          initialGroupId: _group,
        ),
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.of(context).pop(true);
      return;
    }
    if (result == 'created' || result == 'existing') {
      _search.clear();
      setState(() => _group = null);
      if (result == 'created')
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Alumna, matrícula y apoderado principal registrados.',
            ),
          ),
        );
    }
    _reload();
  }

  Future<void> _editStudent(_Student student) async {
    final result = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (context) => StudentEditPage(
          studentId: student.id,
          accessToken: widget.accessToken,
        ),
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.of(context).pop(true);
      return;
    }
    if (result == 'updated') {
      _search.clear();
      setState(() => _group = null);
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Ficha actualizada.')));
      _reload();
      return;
    }
    _reload(page: _page);
  }

  Future<void> _showStudentAccount(_Student student) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => StudentAccountPage(
          accessToken: widget.accessToken,
          studentId: student.id,
        ),
      ),
    );
    if (mounted && expired == true) Navigator.of(context).pop(true);
  }

  Future<void> _showHistory(_Student student) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (context) => StudentHistoryPage(
          studentId: student.id,
          accessToken: widget.accessToken,
        ),
      ),
    );
    if (!mounted) return;
    if (expired == true) {
      Navigator.of(context).pop(true);
      return;
    }
    _reload(page: _page);
  }

  Future<void> _showGroupPeriods(_Student student) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => StudentGroupPeriodsPage(
          studentId: student.id,
          accessToken: widget.accessToken,
        ),
      ),
    );
    if (mounted && expired == true) Navigator.of(context).pop(true);
  }

  Future<void> _manageGuardian(_Student student) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (context) => GuardianshipPage(
          studentId: student.id,
          studentName: student.name,
          accessToken: widget.accessToken,
        ),
      ),
    );
    if (!mounted) return;
    if (expired == true) {
      Navigator.of(context).pop(true);
      return;
    }
    _reload(page: _page);
  }

  Future<void> _showEvaluations(_Student student) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => EvaluationsPage(
          studentId: student.id,
          accessToken: widget.accessToken,
        ),
      ),
    );
    if (mounted && expired == true) Navigator.of(context).pop(true);
  }

  Future<void> _showCategoryProgress(_Student student) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => CategoryProgressPage(
          studentId: student.id,
          accessToken: widget.accessToken,
        ),
      ),
    );
    if (!mounted) return;
    if (expired == true) {
      Navigator.of(context).pop(true);
      return;
    }
    _reload(page: _page);
  }

  Future<void> _showProgress(_Student student) async {
    final expired = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => StudentProgressPage(
          studentId: student.id,
          accessToken: widget.accessToken,
        ),
      ),
    );
    if (!mounted) return;
    if (expired == true) {
      Navigator.of(context).pop(true);
      return;
    }
    _reload(page: _page);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: AppBar(title: const Text('Alumnas')),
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
                  if (widget.canManageGuardianships) ...[
                    FilledButton.icon(
                      onPressed: _busy ? null : _registerStudent,
                      icon: const Icon(Icons.person_add_outlined),
                      label: const Text('Registrar alumna'),
                    ),
                    const SizedBox(height: 16),
                  ],
                  TextField(
                    controller: _search,
                    maxLength: 150,
                    onChanged: _onSearchChanged,
                    decoration: InputDecoration(
                      labelText: 'Buscar alumna por nombre',
                      counterText: '',
                      prefixIcon: const Icon(Icons.search),
                      suffixIcon: _search.text.isEmpty
                          ? null
                          : IconButton(
                              tooltip: 'Limpiar búsqueda',
                              onPressed: () {
                                _search.clear();
                                _reload();
                              },
                              icon: const Icon(Icons.close),
                            ),
                    ),
                  ),
                  const SizedBox(height: 16),
                  DropdownButtonFormField<int>(
                    key: ValueKey(_group),
                    initialValue: _group ?? 0,
                    isExpanded: true,
                    decoration: const InputDecoration(labelText: 'Grupo'),
                    items: [
                      const DropdownMenuItem(
                        value: 0,
                        child: Text('Todos los grupos'),
                      ),
                      for (final group in _groups)
                        DropdownMenuItem(
                          value: group.id,
                          child: Text(group.name),
                        ),
                    ],
                    onChanged: (id) {
                      setState(() => _group = id == 0 ? null : id);
                      _reload();
                    },
                  ),
                  const SizedBox(height: 12),
                  if (_busy)
                    const LinearProgressIndicator(
                      semanticsLabel: 'Consultando alumnas',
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
                      onPressed: _busy ? null : () => _reload(page: _page),
                      icon: const Icon(Icons.refresh),
                      label: const Text('Actualizar'),
                    ),
                  ),
                  if (_loaded) ...[
                    if (_students.isEmpty)
                      const Text('No se encontraron alumnas.')
                    else
                      Padding(
                        padding: const EdgeInsets.only(bottom: 12),
                        child: Text('$_total alumnas encontradas'),
                      ),
                    for (final student in _students)
                      Card.outlined(
                        margin: const EdgeInsets.only(bottom: 10),
                        child: ListTile(
                          leading: const Icon(Icons.person_outline),
                          title: Text(student.name),
                          subtitle: Text(
                            '${student.isWithdrawn ? 'Retirada · ' : ''}Grupo: ${student.groupName ?? 'Sin grupo'}\n'
                            'Categoría: ${student.categoryName ?? 'Sin categoría registrada'}',
                          ),
                          isThreeLine: true,
                          trailing: PopupMenuButton<String>(
                            tooltip: 'Opciones de alumna',
                            enabled: !_busy,
                            onSelected: (action) {
                              if (action == 'progress') {
                                _showProgress(student);
                              } else if (action == 'category-progress') {
                                _showCategoryProgress(student);
                              } else if (action == 'evaluations') {
                                _showEvaluations(student);
                              } else if (action == 'edit') {
                                _editStudent(student);
                              } else if (action == 'guardian') {
                                _manageGuardian(student);
                              } else if (action == 'history') {
                                _showHistory(student);
                              } else if (action == 'group-periods') {
                                _showGroupPeriods(student);
                              } else if (action == 'student-account') {
                                _showStudentAccount(student);
                              }
                            },
                            itemBuilder: (context) => [
                              const PopupMenuItem(
                                value: 'progress',
                                child: ListTile(
                                  leading: Icon(Icons.insights_outlined),
                                  title: Text('Progreso y asistencia'),
                                  contentPadding: EdgeInsets.zero,
                                ),
                              ),
                              const PopupMenuItem(
                                value: 'category-progress',
                                child: ListTile(
                                  leading: Icon(Icons.trending_up),
                                  title: Text('Categoría e historial'),
                                  contentPadding: EdgeInsets.zero,
                                ),
                              ),
                              const PopupMenuItem(
                                value: 'evaluations',
                                child: ListTile(
                                  leading: Icon(Icons.assessment_outlined),
                                  title: Text('Evaluaciones'),
                                  contentPadding: EdgeInsets.zero,
                                ),
                              ),
                              if (widget.canManageGuardianships) ...[
                                const PopupMenuItem(
                                  value: 'student-account',
                                  child: ListTile(
                                    leading: Icon(Icons.person_pin_outlined),
                                    title: Text('Cuenta de alumna'),
                                    contentPadding: EdgeInsets.zero,
                                  ),
                                ),
                                PopupMenuItem(
                                  value: 'edit',
                                  child: ListTile(
                                    leading: Icon(Icons.edit_outlined),
                                    title: Text('Editar ficha'),
                                    contentPadding: EdgeInsets.zero,
                                  ),
                                ),
                                PopupMenuItem(
                                  value: 'guardian',
                                  enabled: !student.isWithdrawn,
                                  child: ListTile(
                                    leading: Icon(
                                      Icons.manage_accounts_outlined,
                                    ),
                                    title: Text('Gestionar tutela'),
                                    contentPadding: EdgeInsets.zero,
                                  ),
                                ),
                                PopupMenuItem(
                                  value: 'history',
                                  child: ListTile(
                                    leading: Icon(Icons.history),
                                    title: Text('Historial de cambios'),
                                    contentPadding: EdgeInsets.zero,
                                  ),
                                ),
                                PopupMenuItem(
                                  value: 'group-periods',
                                  child: ListTile(
                                    leading: Icon(Icons.date_range_outlined),
                                    title: Text('Períodos en grupos'),
                                    contentPadding: EdgeInsets.zero,
                                  ),
                                ),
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
                                : () => _reload(page: _page - 1),
                            icon: const Icon(Icons.chevron_left),
                          ),
                          Text('Página $_page'),
                          IconButton(
                            tooltip: 'Página siguiente',
                            onPressed: _busy || !_hasNext
                                ? null
                                : () => _reload(page: _page + 1),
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
