import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'account_registration_page.dart';
import 'student_registration_page.dart';
import 'activation_code_dialog.dart';
import 'recovery_code_dialog.dart';
import 'request_id.dart';
import 'api_config.dart';
import 'guardian_contact_dialog.dart';

typedef _Account = ({
  int id,
  String name,
  String username,
  String role,
  bool active,
  bool canManageAccess,
  bool requiresActivation,
  bool canIssueActivation,
  bool canIssueRecovery,
});

const _roles = {
  'super_admin': 'Administración',
  'teacher': 'Docente',
  'guardian': 'Apoderado',
  'student': 'Alumna',
  '': 'Sin rol',
};

class _RequestFailed implements Exception {
  const _RequestFailed(this.status, this.message);
  final int status;
  final String message;
}

class AccountsPage extends StatefulWidget {
  const AccountsPage({
    super.key,
    required this.accessToken,
    this.clientFactory,
    this.initialRole = 'guardian',
    this.embedded = false,
  });
  final String accessToken;
  final http.Client Function()? clientFactory;
  final String initialRole;
  final bool embedded;

  @override
  State<AccountsPage> createState() => _AccountsPageState();
}

class _AccountsPageState extends State<AccountsPage> {
  late final http.Client _client;
  final _search = TextEditingController();
  Timer? _searchDebounce;
  String _role = 'guardian';
  int _page = 1;
  int _total = 0;
  bool _hasNext = false;
  bool _reloadQueued = false;
  bool _busy = false;
  bool _issuing = false;
  bool _loaded = false;
  String? _error;
  List<_Account> _accounts = [];

  @override
  void initState() {
    super.initState();
    _client = widget.clientFactory?.call() ?? http.Client();
    _role = widget.initialRole;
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
      var message = switch (response.statusCode) {
        403 => 'Tu cuenta no tiene permiso para gestionar este acceso.',
        400 => 'Revisa los datos de la solicitud.',
        _ => 'No se pudo completar la solicitud.',
      };
      if (response.statusCode == 400 || response.statusCode == 409) {
        final errorBody = jsonDecode(utf8.decode(response.bodyBytes));
        if (errorBody case {'is_active': final String detail}) {
          message = detail;
        } else if (errorBody case {'detail': final String detail}) {
          message = detail;
        }
      }
      throw _RequestFailed(response.statusCode, message);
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
        if (failure.status == 403) _loaded = false;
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

  Future<void> _recoverAccount(_Account account) async {
    if (_busy || _issuing || !account.canIssueRecovery) return;
    setState(() => _issuing = true);
    final result = await showDialog<int>(
      context: context,
      barrierDismissible: false,
      builder: (_) => RecoveryCodeDialog(
        name: account.name,
        username: account.username,
        call: (body) async {
          try {
            final response = await _request(
              'POST',
              '/api/accounts/${account.id}/recovery/',
              body: body,
            );
            final data = jsonDecode(utf8.decode(response.bodyBytes));
            if (data is! Map<String, dynamic>) throw const FormatException();
            return data;
          } on _RequestFailed catch (error) {
            throw RecoveryIssueFailure(error.status);
          }
        },
      ),
    );
    if (!mounted) return;
    setState(() => _issuing = false);
    if (result == 401) {
      Navigator.pop(context, true);
      return;
    }
    if (result == 403) {
      setState(() {
        _accounts = [];
        _loaded = false;
        _error = 'Tu cuenta ya no puede gestionar recuperaciones.';
      });
    }
  }

  Future<void> _load() async {
    _reloadQueued = false;
    final role = _role;
    final term = _search.text.trim();
    final page = _page;
    final path = Uri(
      path: '/api/accounts/',
      queryParameters: {'role': role, 'search': term, 'page': '$page'},
    ).toString();
    final response = await _request('GET', path);
    final body = jsonDecode(utf8.decode(response.bodyBytes));
    if (body is! Map<String, dynamic> ||
        body['results'] is! List ||
        body['count'] is! int ||
        (body['count'] as int) < 0 ||
        (body['next'] != null && body['next'] is! String)) {
      throw const FormatException();
    }
    final results = body['results'] as List;
    final accounts = <_Account>[
      for (final entry in results)
        switch (entry) {
          {
            'id': final int id,
            'name': final String name,
            'username': final String username,
            'role': final String role,
            'is_active': final bool active,
            'can_manage_access': final bool canManageAccess,
            'requires_activation': final bool requiresActivation,
            'can_issue_activation': final bool canIssueActivation,
          }
              when _roles.containsKey(role) =>
            (
              id: id,
              name: name,
              username: username,
              role: role,
              active: active,
              canManageAccess: canManageAccess,
              requiresActivation: requiresActivation,
              canIssueActivation: canIssueActivation,
              canIssueRecovery: entry['can_issue_recovery'] == true,
            ),
          _ => throw const FormatException(),
        },
    ];
    if (!mounted ||
        role != _role ||
        term != _search.text.trim() ||
        page != _page)
      return;
    setState(() {
      _total = body['count'] as int;
      _hasNext = body['next'] != null;
      _accounts = accounts;
      _loaded = true;
    });
  }

  Future<void> _contact(_Account account) async {
    if (_busy || _issuing) return;
    setState(() => _issuing = true);
    Future<Map<String, dynamic>> call(
      String method, [
      Map<String, Object>? body,
    ]) async {
      try {
        final response = await _request(
          method,
          '/api/accounts/${account.id}/contacto/',
          body: body,
        );
        final value = jsonDecode(utf8.decode(response.bodyBytes));
        if (value is! Map<String, dynamic> || value['id'] != account.id)
          throw const FormatException();
        return value;
      } on _RequestFailed catch (error) {
        throw GuardianContactFailure(error.status);
      }
    }

    final result = await showDialog<int>(
      context: context,
      builder: (_) => GuardianContactDialog(
        name: account.name,
        load: () => call('GET'),
        save: (body) => call('POST', body),
      ),
    );
    if (!mounted) return;
    setState(() => _issuing = false);
    if (result == 401) {
      Navigator.pop(context, true);
      return;
    }
    if (result == 403) {
      setState(() {
        _accounts = [];
        _loaded = false;
        _error = 'Tu cuenta ya no puede gestionar contactos.';
      });
    }
  }

  Future<void> _registerAccount() async {
    final role = _role;
    _searchDebounce?.cancel();
    final result = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (context) => role == 'student'
            ? StudentRegistrationPage(
                accessToken: widget.accessToken,
                clientFactory: widget.clientFactory,
              )
            : AccountRegistrationPage(
                accessToken: widget.accessToken,
                role: role,
                clientFactory: widget.clientFactory,
              ),
      ),
    );
    if (!mounted) return;
    if (result == 'expired') {
      Navigator.of(context).pop(true);
      return;
    }
    if (role == 'student' && (result == 'created' || result == 'existing')) {
      _search.clear();
      _reload(page: 1);
      return;
    }
    if (result != null && result.startsWith('created:')) {
      _search.text = result.substring('created:'.length);
      setState(() => _role = role);
      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('Cuenta registrada.')));
      _reload();
      return;
    }
    _reload(page: _page);
  }

  Future<void> _setAccess(_Account account) async {
    final enabled = !account.active;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(
          enabled ? '¿Reactivar el acceso?' : '¿Desactivar el acceso?',
        ),
        content: Text(
          enabled
              ? '${account.name} podrá iniciar sesión con su cuenta de '
                    '${_roles[account.role]}. Se aplicarán sus vínculos y asignaciones vigentes.'
              : 'Se cerrarán las sesiones de ${account.name} y se desactivará su '
                    'acceso como ${_roles[account.role]}.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancelar'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(enabled ? 'Reactivar' : 'Desactivar'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
    await _run(() async {
      await _request(
        'PATCH',
        '/api/accounts/${account.id}/access/',
        body: {'is_active': enabled},
      );
      if (!mounted) return;
      setState(() => _loaded = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            enabled
                ? 'Acceso de ${account.name} reactivado.'
                : 'Acceso de ${account.name} desactivado.',
          ),
        ),
      );
      await _load();
    });
  }

  Future<void> _issueActivationCode(_Account account) async {
    if (_busy || _issuing || !account.canIssueActivation) return;
    setState(() => _issuing = true);
    try {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: const Text('¿Generar un nuevo código?'),
          content: Text(
            'El código anterior de ${account.name} dejará de servir. '
            'Verifica su identidad y entrega el nuevo código presencialmente.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: const Text('Cancelar'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: const Text('Generar código'),
            ),
          ],
        ),
      );
      if (!mounted || confirmed != true) return;
      final identifier = newRequestId();
      await _run(() async {
        final response = await _request(
          'POST',
          '/api/accounts/${account.id}/codigo-activacion/',
          body: {'request_id': identifier},
        );
        final body = jsonDecode(utf8.decode(response.bodyBytes));
        if (response.statusCode != 200 && response.statusCode != 201)
          throw const FormatException();
        if (body case {'id': final int id, 'username': final String username}
            when id == account.id && username == account.username) {
          final activation = ActivationCodeData.read(body['activation']);
          if (response.statusCode == 201 && activation == null)
            throw const FormatException();
          if (!mounted) return;
          if (activation != null) {
            await showActivationCodeDialog(
              context,
              username: username,
              activation: activation,
            );
          } else {
            await showDialog<void>(
              context: context,
              builder: (dialogContext) => AlertDialog(
                title: const Text('El envío ya se procesó'),
                content: const Text(
                  'El código no puede volver a mostrarse. Actualiza la lista antes de generar otro si aún debes entregarlo.',
                ),
                actions: [
                  FilledButton(
                    onPressed: () => Navigator.of(dialogContext).pop(),
                    child: const Text('Aceptar'),
                  ),
                ],
              ),
            );
          }
          await _load();
        } else {
          throw const FormatException();
        }
      });
    } finally {
      if (mounted) setState(() => _issuing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      backgroundColor: theme.colorScheme.surfaceContainerLow,
      appBar: widget.embedded
          ? null
          : AppBar(title: const Text('Cuentas y acceso')),
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 640),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (!widget.embedded)
                    DropdownButtonFormField<String>(
                      initialValue: _role,
                      decoration: const InputDecoration(
                        labelText: 'Tipo de cuenta',
                      ),
                      items: const [
                        DropdownMenuItem(
                          value: 'guardian',
                          child: Text('Apoderados'),
                        ),
                        DropdownMenuItem(
                          value: 'teacher',
                          child: Text('Docentes'),
                        ),
                        DropdownMenuItem(
                          value: 'student',
                          child: Text('Alumnas'),
                        ),
                      ],
                      onChanged: _busy
                          ? null
                          : (value) {
                              if (value == null) return;
                              setState(() => _role = value);
                              _reload();
                            },
                    ),
                  const SizedBox(height: 16),
                  if (_role == 'guardian' ||
                      _role == 'teacher' ||
                      _role == 'student')
                    FilledButton.icon(
                      onPressed: _busy || !_loaded ? null : _registerAccount,
                      icon: const Icon(Icons.person_add_outlined),
                      label: Text(
                        _role == 'student'
                            ? 'Crear alumna'
                            : _role == 'guardian'
                            ? 'Crear apoderado'
                            : 'Crear docente',
                      ),
                    ),
                  const SizedBox(height: 16),
                  if (_role == 'student')
                    const Padding(
                      padding: EdgeInsets.only(bottom: 16),
                      child: Text(
                        'El registro crea su ficha y cuenta en un solo paso. Si la alumna ya tiene una ficha, habilita el acceso desde Alumnas.',
                      ),
                    ),
                  TextField(
                    controller: _search,
                    maxLength: 150,
                    onChanged: _onSearchChanged,
                    decoration: InputDecoration(
                      labelText: 'Buscar por nombre o usuario',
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
                  const SizedBox(height: 12),
                  if (_busy)
                    const LinearProgressIndicator(
                      semanticsLabel: 'Procesando solicitud',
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
                    if (_accounts.isNotEmpty)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 12),
                        child: Text('$_total cuentas encontradas'),
                      ),
                    if (_page > 1 || _hasNext) ...[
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
                      const SizedBox(height: 8),
                    ],
                    if (_accounts.isEmpty)
                      const Text('No se encontraron cuentas.'),
                    for (final account in _accounts)
                      Card.outlined(
                        margin: const EdgeInsets.only(bottom: 12),
                        child: Padding(
                          padding: const EdgeInsets.all(20),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Text(
                                account.name,
                                style: theme.textTheme.titleMedium,
                              ),
                              if (account.name != account.username)
                                Text(account.username),
                              const SizedBox(height: 16),
                              Text(_roles[account.role]!),
                              if (account.role == 'guardian' ||
                                  account.role == 'teacher') ...[
                                const SizedBox(height: 12),
                                OutlinedButton.icon(
                                  onPressed: _busy || _issuing
                                      ? null
                                      : () => _contact(account),
                                  icon: const Icon(Icons.phone_outlined),
                                  label: const Text(
                                    'Datos de contacto e identidad',
                                  ),
                                ),
                              ],
                              const SizedBox(height: 8),
                              Text(
                                account.requiresActivation
                                    ? (account.canIssueActivation
                                          ? 'Pendiente de activación'
                                          : 'Requiere revisión de acceso')
                                    : (account.active
                                          ? 'Acceso activo'
                                          : 'Acceso desactivado'),
                              ),
                              if (account.canIssueActivation) ...[
                                const SizedBox(height: 12),
                                OutlinedButton.icon(
                                  onPressed: _busy || _issuing
                                      ? null
                                      : () => _issueActivationCode(account),
                                  icon: const Icon(Icons.key_outlined),
                                  label: const Text('Generar nuevo código'),
                                ),
                              ],
                              if (account.canIssueRecovery) ...[
                                const SizedBox(height: 12),
                                OutlinedButton.icon(
                                  onPressed: _busy || _issuing
                                      ? null
                                      : () => _recoverAccount(account),
                                  icon: const Icon(Icons.lock_reset),
                                  label: const Text('Recuperar acceso'),
                                ),
                              ],
                              if (account.canManageAccess) ...[
                                const SizedBox(height: 12),
                                FilledButton.icon(
                                  style: FilledButton.styleFrom(
                                    backgroundColor: account.active
                                        ? theme.colorScheme.errorContainer
                                        : theme.colorScheme.primary,
                                    foregroundColor: account.active
                                        ? theme.colorScheme.onErrorContainer
                                        : theme.colorScheme.onPrimary,
                                  ),
                                  onPressed: _busy
                                      ? null
                                      : () => _setAccess(account),
                                  icon: Icon(
                                    account.active
                                        ? Icons.person_off_outlined
                                        : Icons.check_circle_outline,
                                  ),
                                  label: Text(
                                    account.active
                                        ? 'Desactivar acceso'
                                        : 'Reactivar acceso',
                                  ),
                                ),
                              ],
                            ],
                          ),
                        ),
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
